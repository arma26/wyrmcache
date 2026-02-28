# Plugin Docs

Plugins are for external integrations. Core side-effect jobs like `copy` and `move`
are built in and are documented separately until the docs tree is reorganized.

- [curl](curl.md)
- [file_repo_latest](file_repo_latest.md)
- [git](git.md)
- [git_shallow_clone](git_shallow_clone.md)
- [github_release](github_release.md)
- [page_file_links](page_file_links.md)
- [shell](shell.md)
- [wget_crawler](wget_crawler.md)
- [html_index_wget_tar](html_index_wget_tar.md)

Each page documents:

- required and optional fields
- runtime behavior
- OTel timing attributes
- edge cases
- incompatible/conflicting options

## Git Plugin Selection

- `git`:
  - Best as a lightweight trigger/gate.
  - Tracks remote state from `ls-remote`.
  - Does not maintain a working tree checkout for downstream file operations.

- `git_shallow_clone`:
  - Best when you need actual repository files locally.
  - Maintains a shallow working tree and updates it on remote changes.
  - Good for pipelines that copy/move checked-out files (for example into Dropbox).

- `github_release`:
  - Best when you only care about release assets, not repository source trees.
