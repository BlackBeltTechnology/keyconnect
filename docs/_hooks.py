"""MkDocs hook: links from docs pages to source files outside docs/ (`../server/...`) point at GitHub instead.

The Markdown stays readable on GitHub and in editors; only the built site rewrites them.
"""

import re

REPO = "https://github.com/BlackBeltTechnology/keyconnect/blob/main/"
OUTSIDE = re.compile(r"\]\(((?:\.\./)+)((?:server|ops|client|tests|openspec|mockups)/[^)\s]+)\)")


def on_page_markdown(markdown, page, **_):
    depth = page.file.src_uri.count("/")  # ../ needed to reach the repo root from this page

    def fix(m):
        return f"]({REPO}{m.group(2)})" if len(m.group(1)) // 3 == depth + 1 else m.group(0)

    return OUTSIDE.sub(fix, markdown)
