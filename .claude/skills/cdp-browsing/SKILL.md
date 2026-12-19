---
name: cdp-browsing
description: Drive the user's own logged-in Chrome over the Chrome DevTools Protocol (CDP, localhost:9222) to read pages, run JavaScript in them, call a site's own JSON API from inside a logged-in tab, take screenshots, or search the web. Use this skill whenever WebFetch, WebSearch, curl or a site's API fails, is throttled, rate-limited (429), forbidden (403), bot-blocked (captcha, Cloudflare, "unusual traffic", "verify you are human"), returns an empty JavaScript-rendered page, or hits a login wall; for sites that need the user's sessions (LinkedIn, Glassdoor, Kununu); and whenever another skill needs the browser or the `cdp_browser` module. Also use it when the user asks to start, check, restart or troubleshoot that browser.
---

# CDP Browser

The user runs Chrome with a dedicated profile that carries their logged-in sessions (LinkedIn, Glassdoor, Kununu and others). Claude drives it over raw CDP through a WebSocket, using the `cdp_browser` module embedded at the end of this file. Neither an MCP server nor Playwright is used: Playwright's `connect_over_cdp` hangs in this sandbox.

## When to use it

Try WebFetch or WebSearch first; they are faster. Switch to the browser when they fail: HTTP 403 or 429, a captcha or "unusual traffic" page, a near-empty body from a JavaScript-rendered site, a login wall, or a site known to block automated clients.

**The browser acts as the user.** Only read. Never submit forms, post, message, apply, connect, like, or change settings through it unless the user asks for that specific action. Pace page loads a few seconds apart, and back off when a block page appears: a ban lands on the user's own accounts.

## Starting the browser (user side)

`curl -s -m 5 http://localhost:9222/json/version` answers when the browser is up. If it does not, ask the user to paste this into the prompt:

```
! pkill -f 'remote-debugging-port=9222'; sleep 2; nohup bash -c 'while true; do /opt/google/chrome/chrome --remote-debugging-port=9222 --user-data-dir="$HOME/.chromium-profile" >/dev/null 2>&1; sleep 3; done' >/dev/null 2>&1 &
```

It runs Chrome on the `~/.chromium-profile` profile inside a loop that relaunches it about 3 seconds after it exits, so `restart` (below) can recover a degraded browser without the user. Claude Code runs in a container started with `--network host`, so `localhost:9222` reaches the host's Chrome. The same `pkill -f 'remote-debugging-port=9222'` stops both the loop and the browser.

**If Chrome is open but the port does not answer:** open `chrome://version`. **Profile Path** must be under `~/.chromium-profile`. Since Chrome 136 the port flag is silently ignored on the default profile (`~/.config/google-chrome`), so a Chrome started from the desktop launcher, or by any command without `--user-data-dir`, opens no port: close it and start the loop. Run once in the foreground, the chrome command prints `DevTools listening on ws://127.0.0.1:9222/...` on success; the Wayland/Vulkan error printed next to it is harmless.

**If a site shows it logged out**, ask the user to log in in that Chrome window; the profile keeps the session.

## Installing the helper (Claude side)

Run from the repo root each time the skill is loaded. It creates `.venv` if missing (`uv run --with` re-resolves on every call and gets killed before it finishes, hence the persistent venv) and installs the code block at the end of this file into it as the `cdp_browser` module, so an edited block takes effect on the next load.

```bash
[ -x .venv/bin/python ] || uv venv .venv
uv pip install -q --python .venv/bin/python websockets
.venv/bin/python - .claude/skills/cdp-browser/SKILL.md <<'PY'
import pathlib, re, sys, sysconfig
skill = pathlib.Path(sys.argv[1])
site_packages = pathlib.Path(sysconfig.get_paths()["purelib"])
blocks = re.findall(r"^```python (\S+)\n(.*?)^```$", skill.read_text(encoding="utf-8"), re.M | re.S)
for name, body in blocks:
    (site_packages / name).write_text(body, encoding="utf-8")
print(len(blocks), "module(s) installed into", site_packages)
PY
```

## Commands

```bash
.venv/bin/python -m cdp_browser text "<url>"                    # visible page text
.venv/bin/python -m cdp_browser eval "<url>" "<js expression>"  # JSON-serialised value of the expression
.venv/bin/python -m cdp_browser shot "<url>" /tmp/shot.png      # PNG screenshot
.venv/bin/python -m cdp_browser restart                         # close Chrome; the user's loop relaunches it
```

Each page command opens a throwaway tab, loads the URL, waits `--wait` seconds (default 3), optionally scrolls `--scroll <px>` `--scroll-times <n>` times for lazy-loaded lists, prints the result and closes the tab. `eval` awaits promises, so an `(async()=>{...})()` expression works. Return an array or object from it to pull structured data out in one call.

Restart when pages come back empty or stubbed, or calls start failing, while the port still answers. If `restart` reports that the browser did not come back, the loop is not running: ask the user to start it.

## Patterns

- **Searching when WebSearch is throttled:** load a results page and extract the links, e.g. `eval "https://duckduckgo.com/html/?q=<url-encoded query>" "[...document.querySelectorAll('a.result__a')].map(a=>({title:a.innerText,url:new URL(a.href).searchParams.get('uddg')||a.href}))"` (DuckDuckGo wraps each link in a redirect; `uddg` holds the target). Google (`https://www.google.com/search?q=...`, links as `a h3`) works too while it does not show a captcha.
- **A site's own JSON API:** a `fetch()` run by `eval` inside a tab on that site sends the user's cookies. Load any page of the site first, then fetch its API path. Many sites expect a CSRF header taken from a cookie (LinkedIn: `JSESSIONID` as `csrf-token`). This is usually more reliable than scraping rendered pages.
- **Finding which API a page calls:** enable `Network.enable` on a `Tab` and read the `Network.requestWillBeSent` events while the page loads.
- **From Python:** `from cdp_browser import Tab` and use `async with Tab() as tab:` with `await tab.goto(url, wait)`, `await tab.evaluate(js)` and `await tab.send(method, **params)` for any other CDP method. Keep one tab open for a batch of calls instead of a new tab per call.

## Code

```python cdp_browser.py
import argparse
import asyncio
import base64
import json
import sys
import time
import urllib.request

import websockets

ENDPOINT = "http://localhost:9222"
SECONDS_TO_WAIT_FOR_RELAUNCH = 40


def call_devtools_http(method, path):
    request = urllib.request.Request(f"{ENDPOINT}{path}", method=method)
    with urllib.request.urlopen(request, timeout=10) as response:
        body = response.read().decode()
    return json.loads(body) if body.strip().startswith(("{", "[")) else body


class Tab:
    def __init__(self):
        self.info = None
        self.ws = None
        self.next_id = 0

    async def __aenter__(self):
        self.info = call_devtools_http("PUT", "/json/new?about:blank")
        self.ws = await websockets.connect(self.info["webSocketDebuggerUrl"], max_size=None, open_timeout=20)
        await self.send("Page.enable")
        await self.send("Runtime.enable")
        return self

    async def __aexit__(self, *exc):
        if self.ws is not None:
            await self.ws.close()
        if self.info is not None:
            call_devtools_http("GET", f"/json/close/{self.info['id']}")

    async def send(self, method, **params):
        self.next_id += 1
        await self.ws.send(json.dumps({"id": self.next_id, "method": method, "params": params}))
        return await self.wait_for_reply(method, self.next_id)

    async def wait_for_reply(self, method, message_id):
        while True:
            message = json.loads(await self.ws.recv())
            if message.get("id") != message_id:
                continue
            if "error" in message:
                raise RuntimeError(f"{method}: {message['error']}")
            return message["result"]

    async def goto(self, url, wait):
        await self.send("Page.navigate", url=url)
        await asyncio.sleep(wait)

    async def evaluate(self, expression):
        result = await self.send("Runtime.evaluate", expression=expression, returnByValue=True, awaitPromise=True)
        if "exceptionDetails" in result:
            raise RuntimeError(result["exceptionDetails"].get("text", "evaluation failed"))
        return result["result"].get("value")

    async def scroll(self, pixels, wait):
        await self.evaluate(f"window.scrollBy(0, {pixels})")
        await asyncio.sleep(wait)


def fetch_browser_version():
    try:
        return call_devtools_http("GET", "/json/version")
    except Exception:
        return None


async def request_browser_close(debugger_url):
    try:
        async with websockets.connect(debugger_url, max_size=None) as connection:
            await connection.send(json.dumps({"id": 1, "method": "Browser.close"}))
            await asyncio.wait_for(connection.recv(), 5)
    except Exception:
        pass


def wait_for_relaunched_browser():
    for _ in range(SECONDS_TO_WAIT_FOR_RELAUNCH):
        if version := fetch_browser_version():
            return version
        time.sleep(1)
    return None


async def restart_browser():
    if version := fetch_browser_version():
        await request_browser_close(version["webSocketDebuggerUrl"])
    await asyncio.sleep(4)
    if version := wait_for_relaunched_browser():
        print("browser back:", version["webSocketDebuggerUrl"])
    else:
        print("browser did not come back; ask the user to start the relaunch loop (cdp-browser skill)")


async def save_screenshot(tab, out_path):
    shot = await tab.send("Page.captureScreenshot", format="png")
    with open(out_path, "wb") as out:
        out.write(base64.b64decode(shot["data"]))
    print(out_path)


async def print_page_result(tab, args):
    match args.command:
        case "text":
            print(await tab.evaluate("document.body.innerText"))
        case "eval":
            print(json.dumps(await tab.evaluate(args.expression), indent=2, ensure_ascii=False))
        case "shot":
            await save_screenshot(tab, args.out)


async def run_page_command(args):
    async with Tab() as tab:
        await tab.goto(args.url, args.wait)
        for _ in range(args.scroll_times if args.scroll else 0):
            await tab.scroll(args.scroll, args.wait)
        await print_page_result(tab, args)


def add_page_command(commands, name):
    command = commands.add_parser(name)
    command.add_argument("url")
    command.add_argument("--wait", type=float, default=3.0)
    command.add_argument("--scroll", type=int, default=0)
    command.add_argument("--scroll-times", type=int, default=1)
    return command


def build_parser():
    parser = argparse.ArgumentParser(prog="cdp_browser")
    commands = parser.add_subparsers(dest="command", required=True)
    add_page_command(commands, "text")
    add_page_command(commands, "eval").add_argument("expression")
    add_page_command(commands, "shot").add_argument("out", nargs="?", default="screenshot.png")
    commands.add_parser("restart")
    return parser


def main():
    args = build_parser().parse_args()
    command = restart_browser() if args.command == "restart" else run_page_command(args)
    try:
        asyncio.run(command)
    except Exception as error:
        print(f"cdp_browser: {error}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
```
