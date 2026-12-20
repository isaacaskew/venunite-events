# VenuNite Events

On a VenuNite Mac, first follow `$HOME/Development/venunite-ecosystem/AGENTS.md` unless already read.
Resolve shared files there even in a nested or detached worktree. Read the ecosystem
`USER_PERSONAS.md` before product changes. In standalone clones use this contract.

This repo distributes connector configuration and documentation. Server behavior
lives in the hosted service. Keep URLs and authentication instructions consistent
across the manifests, `configs/`, `.mcp.json` and README. Use placeholders for keys.

From a branch off `main`, parse all tracked JSON with
`git ls-files -z '*.json' | xargs -0 -n1 python3 -m json.tool >/dev/null`.
Run both strict Claude manifest checks under README's Development section.
Check the changed client's example against its manifest and include the results
in the PR. Keep the service terms distinct from the configuration licence.
