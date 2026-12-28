# X Research 5.0

Start with CONNECTOR.md and the companion x_research skill. For machine-readable help run `echo '{"op":"schema"}' | python3 bin/x_tool.py`. The Muse runner needs only Python 3.10+ and the standard library. The optional stdio server uses the Python MCP SDK 1.29.0. The legacy x_search.py and x_thread.py are available separately. See the ZIP's README and CLI-v3.md for details. Do not use the optional direct-network flag. Its dependencies are not included.

Includes nyanshiba/muse-tan x_thread.py under the accompanying MIT LICENSE. This independent extension does not modify an existing custom.x_thread connector.
