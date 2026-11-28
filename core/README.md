# corvid-osint

Python engine of [CORVID](https://github.com/kozoukioden/corvid). Provides the `corvid` command line tool, the local API server used by the desktop app and an MCP server.

```bash
pip install -e .
corvid username someuser -p quick
corvid run email.lookup email=someone@example.com
corvid investigate "find someuser and their email" --depth 1
corvid mcp
```

See the main repository README for details.
