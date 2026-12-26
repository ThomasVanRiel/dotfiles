#!/usr/bin/env python3
"""Extract workspace symbols using tree-sitter and stream TSV lines for fzf.

Each output line has 5 tab-separated fields:
  1. ANSI-formatted display string (kind badge + qualified symbol + path:line)
  2. Raw qualified symbol name (e.g. MyStruct::do_thing)
  3. Relative file path
  4. 1-indexed line number
  5. Raw symbol kind
"""

from __future__ import annotations

import argparse
import os
import signal
import subprocess
import sys
from pathlib import Path
from typing import Iterator

import tree_sitter_language_pack as _tslp

_PACK = _tslp.Pack.default() if hasattr(_tslp, "Pack") else None

# Extension -> tree-sitter language name
EXT_LANG: dict[str, str] = {
    ".rs": "rust",
    ".py": "python",
    ".pyi": "python",
    ".ts": "typescript",
    ".mts": "typescript",
    ".cts": "typescript",
    ".tsx": "tsx",
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".jsx": "javascript",
    ".svelte": "svelte",
    ".c": "c",
    ".h": "cpp",
    ".cc": "cpp",
    ".cpp": "cpp",
    ".cxx": "cpp",
    ".hpp": "cpp",
    ".hh": "cpp",
    ".hxx": "cpp",
    ".go": "go",
    ".lua": "lua",
    ".sh": "bash",
    ".bash": "bash",
}

MAX_FILE_BYTES = 1_000_000

# Catppuccin Mocha ANSI 24-bit colors per symbol kind
RESET = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[38;2;108;112;134m"  # Overlay0 #6c7086

KIND_COLOR: dict[str, str] = {
    "fn": "\033[38;2;137;180;250m",        # Blue      #89b4fa
    "method": "\033[38;2;116;199;236m",    # Sapphire  #74c7ec
    "struct": "\033[38;2;249;226;175m",    # Yellow    #f9e2af
    "class": "\033[38;2;249;226;175m",     # Yellow    #f9e2af
    "trait": "\033[38;2;148;226;213m",     # Teal      #94e2d5
    "interface": "\033[38;2;148;226;213m", # Teal      #94e2d5
    "enum": "\033[38;2;250;179;135m",      # Peach     #fab387
    "union": "\033[38;2;250;179;135m",     # Peach     #fab387
    "type": "\033[38;2;203;166;247m",      # Mauve     #cba6f7
    "mod": "\033[38;2;180;190;254m",       # Lavender  #b4befe
    "macro": "\033[38;2;245;194;231m",     # Pink      #f5c2e7
    "const": "\033[38;2;243;139;168m",     # Red       #f38ba8
    "static": "\033[38;2;243;139;168m",    # Red       #f38ba8
    "field": "\033[38;2;166;227;161m",     # Green     #a6e3a1
    "variant": "\033[38;2;166;227;161m",   # Green     #a6e3a1
}

_PARSERS: dict[str, object] = {}


def parser_for(lang: str):
    p = _PARSERS.get(lang)
    if p is None:
        if _PACK is not None:
            p = _PACK.parser(lang)
        else:
            p = _tslp.get_parser(lang)
        _PARSERS[lang] = p
    return p


def node_text(node, src: bytes) -> str:
    return src[node.start_byte : node.end_byte].decode("utf-8", errors="replace")


# ---------- Rust ----------

def _rust_base_type(node, src: bytes) -> str:
    if node is None:
        return ""
    t = node.type
    if t == "generic_type":
        inner = node.child_by_field_name("type")
        return _rust_base_type(inner, src) if inner else node_text(node, src)
    if t in ("reference_type", "pointer_type"):
        inner = node.child_by_field_name("type")
        return _rust_base_type(inner, src) if inner else node_text(node, src)
    if t == "scoped_type_identifier":
        path = node.child_by_field_name("path")
        name = node.child_by_field_name("name")
        if path and name:
            return f"{_rust_base_type(path, src)}::{node_text(name, src)}"
    return node_text(node, src).strip()


def extract_rust(root, src: bytes, detailed: bool) -> Iterator[tuple[str, str, int]]:
    def walk(node, scope: list[str], in_container: bool = False):
        for child in node.children:
            t = child.type

            if t == "struct_item":
                name_n = child.child_by_field_name("name")
                if not name_n:
                    continue
                name = node_text(name_n, src)
                qname = "::".join([*scope, name])
                yield ("struct", qname, name_n.start_point.row + 1)
                if detailed:
                    body = child.child_by_field_name("body")
                    if body and body.type == "field_declaration_list":
                        for f in body.children:
                            if f.type == "field_declaration":
                                fn = f.child_by_field_name("name")
                                if fn:
                                    yield ("field", f"{qname}.{node_text(fn, src)}", fn.start_point.row + 1)

            elif t == "enum_item":
                name_n = child.child_by_field_name("name")
                if not name_n:
                    continue
                name = node_text(name_n, src)
                qname = "::".join([*scope, name])
                yield ("enum", qname, name_n.start_point.row + 1)
                if detailed:
                    body = child.child_by_field_name("body")
                    if body and body.type == "enum_variant_list":
                        for v in body.children:
                            if v.type == "enum_variant":
                                vn = v.child_by_field_name("name")
                                if vn:
                                    yield ("variant", f"{qname}::{node_text(vn, src)}", vn.start_point.row + 1)

            elif t == "trait_item":
                name_n = child.child_by_field_name("name")
                if not name_n:
                    continue
                name = node_text(name_n, src)
                qname = "::".join([*scope, name])
                yield ("trait", qname, name_n.start_point.row + 1)
                body = child.child_by_field_name("body")
                if body:
                    yield from walk(body, [*scope, name], in_container=True)

            elif t == "impl_item":
                ty_n = child.child_by_field_name("type")
                tr_n = child.child_by_field_name("trait")
                ty = _rust_base_type(ty_n, src)
                if not ty:
                    continue
                if tr_n:
                    tr = _rust_base_type(tr_n, src)
                    container = f"<{ty} as {tr}>"
                else:
                    container = ty
                body = child.child_by_field_name("body")
                if body:
                    yield from walk(body, [*scope, container], in_container=True)

            elif t in ("function_item", "function_signature_item"):
                name_n = child.child_by_field_name("name")
                if name_n:
                    name = node_text(name_n, src)
                    qname = "::".join([*scope, name])
                    kind = "method" if in_container else "fn"
                    yield (kind, qname, name_n.start_point.row + 1)

            elif t in ("type_item", "associated_type"):
                name_n = child.child_by_field_name("name")
                if name_n:
                    yield ("type", "::".join([*scope, node_text(name_n, src)]), name_n.start_point.row + 1)

            elif t == "const_item":
                name_n = child.child_by_field_name("name")
                if name_n:
                    yield ("const", "::".join([*scope, node_text(name_n, src)]), name_n.start_point.row + 1)

            elif t == "static_item":
                name_n = child.child_by_field_name("name")
                if name_n:
                    yield ("static", "::".join([*scope, node_text(name_n, src)]), name_n.start_point.row + 1)

            elif t == "macro_definition":
                name_n = child.child_by_field_name("name")
                if name_n:
                    yield ("macro", "::".join([*scope, node_text(name_n, src)]), name_n.start_point.row + 1)

            elif t == "mod_item":
                name_n = child.child_by_field_name("name")
                if not name_n:
                    continue
                name = node_text(name_n, src)
                yield ("mod", "::".join([*scope, name]), name_n.start_point.row + 1)
                body = child.child_by_field_name("body")
                if body:
                    yield from walk(body, [*scope, name], in_container=False)

    yield from walk(root, [])


# ---------- Python ----------

def extract_python(root, src: bytes, detailed: bool) -> Iterator[tuple[str, str, int]]:
    def walk(node, scope: list[str], in_class: bool = False):
        for child in node.children:
            t = child.type
            if t == "decorated_definition":
                defn = child.child_by_field_name("definition")
                if defn:
                    yield from walk_one(defn, scope, in_class)
            else:
                yield from walk_one(child, scope, in_class)

    def walk_one(node, scope: list[str], in_class: bool):
        t = node.type
        if t == "class_definition":
            name_n = node.child_by_field_name("name")
            if not name_n:
                return
            name = node_text(name_n, src)
            qname = ".".join([*scope, name])
            yield ("class", qname, name_n.start_point.row + 1)
            body = node.child_by_field_name("body")
            if body:
                yield from walk(body, [*scope, name], in_class=True)

        elif t == "function_definition":
            name_n = node.child_by_field_name("name")
            if name_n:
                name = node_text(name_n, src)
                qname = ".".join([*scope, name])
                yield ("method" if in_class else "fn", qname, name_n.start_point.row + 1)

        elif detailed and t in ("assignment", "expression_statement"):
            expr = node if t == "assignment" else (node.named_children[0] if node.named_children else None)
            if expr and expr.type == "assignment":
                left = expr.child_by_field_name("left")
                if left and left.type == "identifier":
                    name = node_text(left, src)
                    if in_class:
                        yield ("field", ".".join([*scope, name]), left.start_point.row + 1)
                    elif name.isupper() and not name.startswith("_"):
                        yield ("const", name, left.start_point.row + 1)

    yield from walk(root, [])


# ---------- TypeScript / TSX / JavaScript ----------

def extract_ts_js(root, src: bytes, detailed: bool, line_offset: int = 0) -> Iterator[tuple[str, str, int]]:
    def walk(node, scope: list[str], in_type: bool = False):
        for child in node.children:
            t = child.type
            if t == "export_statement":
                decl = child.child_by_field_name("declaration")
                if decl:
                    yield from walk_one(decl, scope, in_type)
            else:
                yield from walk_one(child, scope, in_type)

    def walk_one(node, scope: list[str], in_type: bool):
        t = node.type
        if t in ("class_declaration", "abstract_class_declaration"):
            name_n = node.child_by_field_name("name")
            if not name_n:
                return
            name = node_text(name_n, src)
            qname = ".".join([*scope, name])
            yield ("class", qname, name_n.start_point.row + 1 + line_offset)
            body = node.child_by_field_name("body")
            if body:
                yield from walk(body, [*scope, name], in_type=True)

        elif t == "interface_declaration":
            name_n = node.child_by_field_name("name")
            if not name_n:
                return
            name = node_text(name_n, src)
            qname = ".".join([*scope, name])
            yield ("interface", qname, name_n.start_point.row + 1 + line_offset)
            body = node.child_by_field_name("body")
            if body:
                yield from walk(body, [*scope, name], in_type=True)

        elif t == "type_alias_declaration":
            name_n = node.child_by_field_name("name")
            if name_n:
                yield ("type", ".".join([*scope, node_text(name_n, src)]), name_n.start_point.row + 1 + line_offset)

        elif t == "enum_declaration":
            name_n = node.child_by_field_name("name")
            if not name_n:
                return
            name = node_text(name_n, src)
            qname = ".".join([*scope, name])
            yield ("enum", qname, name_n.start_point.row + 1 + line_offset)
            if detailed:
                body = node.child_by_field_name("body")
                if body:
                    for m in body.named_children:
                        if m.type == "enum_assignment":
                            mn = m.child_by_field_name("name")
                        elif m.type == "property_identifier":
                            mn = m
                        else:
                            mn = None
                        if mn:
                            yield ("variant", f"{qname}.{node_text(mn, src)}", mn.start_point.row + 1 + line_offset)

        elif t in ("function_declaration", "generator_function_declaration"):
            name_n = node.child_by_field_name("name")
            if name_n:
                yield ("fn", ".".join([*scope, node_text(name_n, src)]), name_n.start_point.row + 1 + line_offset)

        elif t in ("method_definition", "method_signature", "abstract_method_signature"):
            name_n = node.child_by_field_name("name")
            if name_n:
                yield ("method", ".".join([*scope, node_text(name_n, src)]), name_n.start_point.row + 1 + line_offset)

        elif detailed and in_type and t in ("public_field_definition", "field_definition", "property_signature"):
            name_n = node.child_by_field_name("name")
            if name_n:
                yield ("field", ".".join([*scope, node_text(name_n, src)]), name_n.start_point.row + 1 + line_offset)

        elif not in_type and t in ("lexical_declaration", "variable_declaration"):
            is_const = src[node.start_byte : node.start_byte + 5] == b"const"
            for d in node.named_children:
                if d.type != "variable_declarator":
                    continue
                name_n = d.child_by_field_name("name")
                val_n = d.child_by_field_name("value")
                if not (name_n and name_n.type == "identifier"):
                    continue
                if val_n and val_n.type in ("arrow_function", "function_expression", "function"):
                    yield ("fn", ".".join([*scope, node_text(name_n, src)]), name_n.start_point.row + 1 + line_offset)
                elif detailed and is_const:
                    yield ("const", ".".join([*scope, node_text(name_n, src)]), name_n.start_point.row + 1 + line_offset)

        elif t in ("internal_module", "module"):
            name_n = node.child_by_field_name("name")
            body = node.child_by_field_name("body")
            if name_n and body:
                name = node_text(name_n, src).strip("\"'")
                yield ("mod", ".".join([*scope, name]), name_n.start_point.row + 1 + line_offset)
                yield from walk(body, [*scope, name], in_type=False)

    yield from walk(root, [])


def extract_svelte(root, src: bytes, detailed: bool) -> Iterator[tuple[str, str, int]]:
    ts_parser = parser_for("typescript")
    for child in root.children:
        if child.type == "script_element":
            for sub in child.children:
                if sub.type == "raw_text":
                    script_src = src[sub.start_byte : sub.end_byte]
                    tree = ts_parser.parse(script_src)
                    yield from extract_ts_js(tree.root_node, script_src, detailed, line_offset=sub.start_point.row)


# ---------- C / C++ ----------

def _c_decl_name(node, src: bytes):
    """Unwrap declarator wrappers to find the symbol name node and whether it's a function."""
    is_func = False
    cur = node
    while cur is not None:
        t = cur.type
        if t == "function_declarator":
            is_func = True
            cur = cur.child_by_field_name("declarator")
        elif t in ("pointer_declarator", "reference_declarator", "array_declarator", "parenthesized_declarator"):
            cur = cur.child_by_field_name("declarator") or (cur.named_children[0] if cur.named_children else None)
        elif t in ("identifier", "field_identifier", "type_identifier", "qualified_identifier", "destructor_name", "operator_name"):
            return cur, is_func
        else:
            inner = cur.child_by_field_name("declarator")
            if inner is None:
                return None, is_func
            cur = inner
    return None, is_func


def extract_c_cpp(root, src: bytes, detailed: bool) -> Iterator[tuple[str, str, int]]:
    def walk(node, scope: list[str], in_type: bool = False):
        for child in node.children:
            yield from walk_one(child, scope, in_type)

    def walk_one(node, scope: list[str], in_type: bool):
        t = node.type

        if t in ("template_declaration", "linkage_specification"):
            body = node.child_by_field_name("body")
            if body:
                yield from walk(body, scope, in_type)
            else:
                for sub in node.named_children:
                    if sub.type not in ("template_parameter_list", "string_literal"):
                        yield from walk_one(sub, scope, in_type)

        elif t == "namespace_definition":
            name_n = node.child_by_field_name("name")
            body = node.child_by_field_name("body")
            next_scope = [*scope, node_text(name_n, src)] if name_n else scope
            if name_n:
                yield ("mod", "::".join(next_scope), name_n.start_point.row + 1)
            if body:
                yield from walk(body, next_scope, in_type=False)

        elif t in ("struct_specifier", "class_specifier", "union_specifier"):
            body = node.child_by_field_name("body")
            name_n = node.child_by_field_name("name")
            if body and name_n:
                kind = t.split("_")[0]
                name = node_text(name_n, src)
                qname = "::".join([*scope, name])
                yield (kind, qname, name_n.start_point.row + 1)
                yield from walk(body, [*scope, name], in_type=True)

        elif t == "enum_specifier":
            body = node.child_by_field_name("body")
            name_n = node.child_by_field_name("name")
            if body and name_n:
                name = node_text(name_n, src)
                qname = "::".join([*scope, name])
                yield ("enum", qname, name_n.start_point.row + 1)
                if detailed:
                    for e in body.named_children:
                        if e.type == "enumerator":
                            en = e.child_by_field_name("name")
                            if en:
                                yield ("variant", f"{qname}::{node_text(en, src)}", en.start_point.row + 1)

        elif t == "type_definition":
            decl = node.child_by_field_name("declarator")
            name_n, _ = _c_decl_name(decl, src)
            if name_n:
                yield ("type", "::".join([*scope, node_text(name_n, src)]), name_n.start_point.row + 1)

        elif t == "alias_declaration":
            name_n = node.child_by_field_name("name")
            if name_n:
                yield ("type", "::".join([*scope, node_text(name_n, src)]), name_n.start_point.row + 1)

        elif t == "function_definition":
            decl = node.child_by_field_name("declarator")
            name_n, _ = _c_decl_name(decl, src)
            if name_n:
                name = node_text(name_n, src)
                qname = "::".join([*scope, name])
                kind = "method" if (in_type or "::" in name) else "fn"
                yield (kind, qname, name_n.start_point.row + 1)

        elif in_type and t == "field_declaration":
            decl = node.child_by_field_name("declarator")
            name_n, is_func = _c_decl_name(decl, src)
            if name_n:
                name = node_text(name_n, src)
                if is_func:
                    yield ("method", "::".join([*scope, name]), name_n.start_point.row + 1)
                elif detailed:
                    yield ("field", f"{'::'.join(scope)}.{name}", name_n.start_point.row + 1)

        elif in_type and t == "declaration":
            decl = node.child_by_field_name("declarator")
            name_n, is_func = _c_decl_name(decl, src)
            if name_n and is_func:
                yield ("method", "::".join([*scope, node_text(name_n, src)]), name_n.start_point.row + 1)

        elif t in ("preproc_def", "preproc_function_def"):
            name_n = node.child_by_field_name("name")
            if name_n:
                yield ("macro", node_text(name_n, src), name_n.start_point.row + 1)

    yield from walk(root, [])


# ---------- Go ----------

def extract_go(root, src: bytes, detailed: bool) -> Iterator[tuple[str, str, int]]:
    for child in root.children:
        t = child.type
        if t == "function_declaration":
            name_n = child.child_by_field_name("name")
            if name_n:
                yield ("fn", node_text(name_n, src), name_n.start_point.row + 1)
        elif t == "method_declaration":
            name_n = child.child_by_field_name("name")
            recv = child.child_by_field_name("receiver")
            recv_ty = ""
            if recv:
                for p in recv.named_children:
                    if p.type == "parameter_declaration":
                        ty = p.child_by_field_name("type")
                        if ty:
                            recv_ty = node_text(ty, src).lstrip("*")
            if name_n:
                qname = f"{recv_ty}.{node_text(name_n, src)}" if recv_ty else node_text(name_n, src)
                yield ("method", qname, name_n.start_point.row + 1)
        elif t == "type_declaration":
            for spec in child.named_children:
                if spec.type != "type_spec":
                    continue
                name_n = spec.child_by_field_name("name")
                ty_n = spec.child_by_field_name("type")
                if not name_n:
                    continue
                name = node_text(name_n, src)
                if ty_n and ty_n.type == "struct_type":
                    yield ("struct", name, name_n.start_point.row + 1)
                    if detailed:
                        for fl in ty_n.named_children:
                            if fl.type == "field_declaration_list":
                                for f in fl.named_children:
                                    if f.type == "field_declaration":
                                        fn = f.child_by_field_name("name")
                                        if fn:
                                            yield ("field", f"{name}.{node_text(fn, src)}", fn.start_point.row + 1)
                elif ty_n and ty_n.type == "interface_type":
                    yield ("interface", name, name_n.start_point.row + 1)
                    if detailed:
                        for m in ty_n.named_children:
                            if m.type == "method_elem":
                                mn = m.child_by_field_name("name")
                                if mn:
                                    yield ("method", f"{name}.{node_text(mn, src)}", mn.start_point.row + 1)
                else:
                    yield ("type", name, name_n.start_point.row + 1)
        elif detailed and t == "const_declaration":
            for spec in child.named_children:
                if spec.type == "const_spec":
                    name_n = spec.child_by_field_name("name")
                    if name_n:
                        yield ("const", node_text(name_n, src), name_n.start_point.row + 1)


# ---------- Lua / Bash ----------

def extract_lua(root, src: bytes, detailed: bool) -> Iterator[tuple[str, str, int]]:
    def walk(node):
        for child in node.children:
            if child.type == "function_declaration":
                name_n = child.child_by_field_name("name")
                if name_n:
                    name = node_text(name_n, src)
                    kind = "method" if (":" in name or "." in name) else "fn"
                    yield (kind, name, name_n.start_point.row + 1)
            elif child.type in ("block", "chunk"):
                yield from walk(child)

    yield from walk(root)


def extract_bash(root, src: bytes, detailed: bool) -> Iterator[tuple[str, str, int]]:
    for child in root.children:
        if child.type == "function_definition":
            name_n = child.child_by_field_name("name")
            if name_n:
                yield ("fn", node_text(name_n, src), name_n.start_point.row + 1)


EXTRACTORS = {
    "rust": extract_rust,
    "python": extract_python,
    "typescript": extract_ts_js,
    "tsx": extract_ts_js,
    "javascript": extract_ts_js,
    "svelte": extract_svelte,
    "c": extract_c_cpp,
    "cpp": extract_c_cpp,
    "go": extract_go,
    "lua": extract_lua,
    "bash": extract_bash,
}


def iter_files(root: Path) -> Iterator[Path]:
    """List workspace files using fd (respecting .gitignore), falling back to os.walk."""
    try:
        proc = subprocess.Popen(
            ["fd", "--type", "f", "--hidden", "--exclude", ".git", "--strip-cwd-prefix"],
            cwd=root,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        assert proc.stdout is not None
        for line in proc.stdout:
            rel = line.rstrip("\n")
            if rel and Path(rel).suffix.lower() in EXT_LANG:
                yield Path(rel)
        proc.wait()
        return
    except FileNotFoundError:
        pass

    skip_dirs = {".git", "target", "node_modules", ".venv", "venv", "__pycache__", "dist", "build"}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in skip_dirs]
        for fname in filenames:
            if Path(fname).suffix.lower() in EXT_LANG:
                yield Path(dirpath, fname).relative_to(root)


def extract_file(root: Path, rel: Path, detailed: bool) -> Iterator[tuple[str, str, int]]:
    lang = EXT_LANG.get(rel.suffix.lower())
    if not lang:
        return
    full = root / rel
    try:
        if full.stat().st_size > MAX_FILE_BYTES:
            return
        src = full.read_bytes()
    except OSError:
        return

    tree = parser_for(lang).parse(src)
    yield from EXTRACTORS[lang](tree.root_node, src, detailed)


def main() -> int:
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)

    ap = argparse.ArgumentParser(description="Stream tree-sitter symbols as TSV for fzf.")
    ap.add_argument("--detailed", action="store_true", help="Include struct fields, enum variants, constants")
    ap.add_argument("dir", nargs="?", default=".", help="Workspace directory (default: .)")
    args = ap.parse_args()

    root = Path(args.dir).resolve()
    out = sys.stdout

    try:
        for rel in iter_files(root):
            rel_str = rel.as_posix()
            wrote = False
            for kind, sym, line in extract_file(root, rel, args.detailed):
                # Keep TSV structure intact if a weird macro/name contains control chars
                sym_clean = " ".join(sym.split())
                color = KIND_COLOR.get(kind, "")
                display = f"{color}{kind:<9}{RESET} {BOLD}{sym_clean}{RESET}  {DIM}{rel_str}:{line}{RESET}"
                out.write(f"{display}\t{sym_clean}\t{rel_str}\t{line}\t{kind}\n")
                wrote = True
            if wrote:
                out.flush()
    except BrokenPipeError:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
