---
title: wyrmcache-docs
section: 7
header: Miscellaneous Information Manual
date: February 2026
---

# NAME

wyrmcache-docs - documentation map for wheel-installed wyrmcache docs

# DESCRIPTION

This page provides a reading path through all documentation installed from the wheel.

# START HERE

1. `man wyrmcache`  
   CLI entry point and runtime commands.
2. `man 5 wyrmcache-config`  
   Configuration structure and scope precedence.
3. `man 7 wyrmcache-overview`  
   Quick start and workflow orientation.
4. `man 7 wyrmcache-scopes`  
   Config inheritance and exceptions.
5. `man 7 wyrmcache-otel`  
   OpenTelemetry setup and troubleshooting.
6. `man 7 wyrmcache-plugins`  
   Plugin index and plugin-specific pages.

# PLUGIN PAGES

- `man 7 wyrmcache-plugin-curl`
- `man 7 wyrmcache-plugin-file-copy`
- `man 7 wyrmcache-plugin-file-move`
- `man 7 wyrmcache-plugin-git`
- `man 7 wyrmcache-plugin-github-release`
- `man 7 wyrmcache-plugin-html-index-wget-tar`
- `man 7 wyrmcache-plugin-shell`
- `man 7 wyrmcache-plugin-wget-crawler`

# INSTALLED MARKDOWN DOCS

When you install from a wheel, Markdown docs are available under:

`<python data path>/share/doc/wyrmcache/`

and plugin docs under:

`<python data path>/share/doc/wyrmcache/plugins/`

You can print those exact installed paths with:

`wyrmcache --man-docs`

# SEE ALSO

**wyrmcache**(1), **wyrmcache-config**(5), **wyrmcache-plugins**(7)
