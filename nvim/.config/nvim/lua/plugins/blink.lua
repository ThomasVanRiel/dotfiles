return {
  {
    "saghen/blink.cmp",
    keys = {
      {
        "<leader>uq",
        function()
          vim.g.blink_enabled = vim.g.blink_enabled == false
          vim.notify("blink.cmp " .. (vim.g.blink_enabled == false and "disabled" or "enabled"))
        end,
        desc = "Toggle blink.cmp",
      },
    },
    opts = {
      enabled = function()
        return vim.g.blink_enabled ~= false
      end,
    },
  },
}
