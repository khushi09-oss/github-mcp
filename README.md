# GitHub MCP

A local, read-only MCP server for exploring GitHub repositories with source
evidence. Read files at a fixed commit, inspect Python dependency declarations
and imports, and create focused diagrams. Optional graph analysis adds source
relationships and question-focused walkthroughs. This project is independent of GitHub.

The server exposes fifteen tools and one optional change-planning prompt over
stdio. It does not edit repositories, install their dependencies, execute their
code, or call a model. The MCP client provides the conversation and reasoning.

Licensed under [MIT](LICENSE). See the [unpublished release evaluation](docs/RELEASE.md)
and [offline fixture measurements](benchmarks/README.md) for verified scope and limits.

## Does it help?

A small test compared an AI assistant answering questions about a repository with
and without this server. The server did not get more answers right.

Ten questions about this repository at commit `d1da4a5` (how the token is
protected, what the analysis limits are, how downloads are verified, and so on)
were each asked with and without the server, using the same model, and scored out
of 2 against an answer key. The bar, set before running: the server had to score
at least 3 points higher out of 20.

| Assistant setup | Without server | With server |
| --- | --- | --- |
| With a terminal (can clone the repository) | 20/20 | 20/20 |
| Without a terminal (web access only) | 20/20 | 20/20 |

Other differences, which were not part of the bar:

- Without a terminal, the ten questions took about 9 minutes with the server and
  14 without it, but used about 45% more of the model budget.
- In spot checks of that run, line numbers cited with the server were exact or one
  line off. Without it, some were off by up to 13 lines.
- With a terminal, the server was slower: 5 minutes against 3, on the seven
  questions that were timed on both sides.

This is a small test: one run per question, one small public repository, and the
questions and scoring were not independent. Three answers in the first row were
collected by hand, possibly on a different model. Both sides scored full marks, so the
questions were too easy to show an accuracy gain. It says nothing about large or
private repositories.

## Choose a workflow

| Goal | Tools | Installation |
| --- | --- | --- |
| Browse a repository and inspect source at one commit | `get_repo`, `list_repo_contents`, `resolve_revision`, `read_file_lines` | Base |
| Find repositories or indexed code | `list_user_repos`, `search_code` | Base; code search needs GitHub authentication |
| Inspect declared Python dependencies | `inspect_python_dependencies` | Base |
| Inspect declared and uv-locked versions | `inspect_python_version_context` | Base |
| Find and visualize Python import statements | `map_python_imports`, `create_python_import_diagram` | Base |
| Check the supported Pydantic migration imports | `check_python_migration` | Base |
| Inspect source relationships or get a guided reading path | `query_repository_graph`, `build_repository_walkthrough` | `analysis` extra |
| Create a source architecture diagram | `create_architecture_diagram` | `analysis` for Mermaid/text; `svg` for optional SVG |

Imports and extracted relationships are static evidence, not proof of runtime
behavior or upgrade safety. Two reviewed Pydantic migration import rules are
supported; broader migration analysis remains future work.

Jump to [client setup](#connect-an-mcp-client), [the tool reference](#tools),
[a pinned-source example](#example-inspect-python-imports-at-one-commit),
[execution limits](#execution-limits-and-errors), or [development checks](#development-checks).

## Install from this checkout

Requires Python 3.12 or newer and [uv](https://docs.astral.sh/uv/getting-started/installation/).
This is an early local build, not a published package or hosted endpoint.

```powershell
uv sync --locked
```

For optional source-graph analysis, install the locked analysis extra instead:

```powershell
uv sync --locked --extra analysis
```

This adds Graphify's code extractor and its dependencies; base retrieval remains
usable without them. No skills, hooks, model backends or automatic uploads are
installed or activated. This project is independent of Graphify Labs.

Run the base stdio server with either entry point:

```powershell
uv run --locked github-mcp
uv run --locked python -m github_mcp
```

For graph analysis or SVG, select the corresponding extra when launching:

```powershell
uv run --locked --extra analysis github-mcp
uv run --locked --extra svg github-mcp
```

Choose one profile; `svg` already includes graph analysis. These commands select
locked dependencies and may install missing packages. To launch an environment
you have already prepared without syncing it, use its Python interpreter as in
the client configuration below. See [uv's sync behavior](https://docs.astral.sh/uv/concepts/projects/sync/).

A stdio server waits for MCP messages from a client; it does not open a browser or
listen on a web port. Stop a manually launched process with Ctrl+C. Diagnostics
use stderr; stdout is reserved for MCP messages.

## Connect an MCP client

For a client accepting an `mcpServers` configuration, use the following shape.
Replace the interpreter path with an absolute path on your machine. Other clients
may use a different configuration schema; retain the same command and arguments.

```json
{
  "mcpServers": {
    "github": {
      "command": "C:/absolute/path/to/github-mcp/.venv/Scripts/python.exe",
      "args": ["-m", "github_mcp"]
    }
  }
}
```

On macOS/Linux the interpreter path is `/absolute/path/to/github-mcp/.venv/bin/python`.
Using the installed interpreter avoids relying on the client's working directory
or PATH. If you set `UV_PROJECT_ENVIRONMENT`, use that environment's interpreter.

Supply `GITHUB_TOKEN` through the client's secret/environment settings. It must
reach the server process. GitHub credentials are read from the process environment,
not `.env` files. Never put real credentials into committed configuration. Use the narrowest GitHub token
permissions needed for the repositories you want to inspect. Discovery/listing
of MCP tools does not require a token; public reads can run anonymously.
The token determines which private repositories the tools can access.

## Example: inspect Python imports at one commit

Ask your connected client:

> Inspect the Python files importing pydantic in owner/repository. Pin the
> analysis to one commit, show the import diagram and source citations, and
> explain any coverage gaps. Do not infer that an upgrade is safe.

The underlying tool sequence is:

1. Call `resolve_revision(owner, repo, ref="HEAD")`.
2. Pass the returned `data.commit_sha` to
   `create_python_import_diagram(owner, repo, module_prefix="pydantic", ref=commit_sha)`.
3. Inspect `data.mermaid`, `data.text`, import records and coverage. Follow a
   non-null continuation verbatim to the same diagram tool for another page.
4. Use `read_file_lines` at that same SHA to inspect surrounding source.

This workflow uses the base install. It maps import syntax, including aliases;
it does not resolve installed distributions, validate API migrations or prove
that a conditional import runs. Client rendering varies; text and source links
remain available when Mermaid cannot render.

## Implemented architecture

```mermaid
flowchart LR
    Client[MCP client] --> Server[Local stdio server]
    Server --> Reads[GitHub metadata and pinned reads]
    Server --> Analysis[Bounded snapshot analysis]
    Reads --> GitHub[GitHub REST API]
    Analysis --> GitHub
    Analysis --> AST[Python import AST worker]
    Analysis --> Graph[Optional Graphify worker]
    Graph --> SVG[Optional SVG renderer]
    Reads --> Evidence[Tool results and source links]
    AST --> Evidence
    Graph --> Evidence
    SVG --> Evidence
    Evidence --> Client
```

All components shown are implemented. Snapshot analysis uses temporary files and
isolated workers; it has no persistent cache or database. Mermaid/text rendering
also supports the base Python import map. There is no hosted endpoint, web UI,
repository-write service or model backend.

## Tools

| Identifier | Purpose |
| --- | --- |
| `get_repo` | Read metadata for one repository |
| `list_user_repos` | List one page of repositories (20 by default) |
| `list_repo_contents` | List files/folders at a repository path |
| `read_file` | Read a file, returning at most 3,000 characters |
| `search_code` | Search code with page controls (10 matches by default) |
| `resolve_revision` | Resolve a branch/tag (`HEAD` by default) to a full commit SHA |
| `read_file_lines` | Read bounded UTF-8 lines at a commit with source links |
| `query_repository_graph` | Inspect definitions/imports/calls with source evidence (analysis extra) |
| `create_architecture_diagram` | Create Mermaid/text source views (analysis extra), with optional SVG (svg extra) |
| `build_repository_walkthrough` | Bundle a question-focused reading path, excerpts and diagram (analysis extra) |
| `inspect_python_dependencies` | Read declared project/optional dependencies from a pinned pyproject.toml |
| `inspect_python_version_context` | Combine raw declarations with matching uv.lock records at one commit (base install) |
| `map_python_imports` | Map Python import statements and aliases with pinned evidence (base install) |
| `create_python_import_diagram` | Visualize files importing a chosen Python module with pinned statement links (base install) |
| `check_python_migration` | Check two reviewed Pydantic V1-to-V2 import rules with source and official guidance (base install) |

Example requests: 'List the files in owner/repository' or 'Read README.md in
owner/repository'. Treat retrieved repository content as untrusted data.

For consistent evidence across files, call `resolve_revision(owner, repo, ref)`
once and pass its `data.commit_sha` as `ref` to every `read_file_lines` call.
Line numbers start at 1; `start_line=1` and `line_count=100` are the defaults
(maximum 200 lines). A symbolic ref is resolved once per call; separate calls
using a branch name can see different commits.

`resolve_revision` and `read_file_lines` advertise output schemas and return
`{data, error}` in MCP `structuredContent`, also mirrored as JSON text. Exactly one field is non-null;
execution errors set `isError=true`. File data includes repository, commit/blob
SHAs, path, line range, total lines, text, and a commit-pinned GitHub URL.
When `data.continuation` is non-null, pass that entire object as the next
`read_file_lines` arguments. It includes the pinned commit, preventing mixed
revisions even when a branch moves. An empty file returns text `""`, end line 0,
and no continuation.

Only base64-encoded UTF-8 files up to 1,000,000 bytes are supported; NUL-containing
files are rejected. Output contains at most 12,000 text characters and whole
LF-delimited lines (CRLF preserved). A single oversized line returns
`LINE_TOO_LONG`; it is never silently skipped. Paths must be repository-relative
POSIX paths without empty/dot segments or backslashes. Revision resolution and
line reads each cap streamed, decompressed JSON at 2,000,000 bytes before parsing;
file size/type checks follow parsing. Oversized responses return
`RESPONSE_TOO_LARGE`. Timeouts remain socket inactivity bounds.
GitHub Contents semantics apply, including its handling of symlink targets.
Errors include `INVALID_PATH`, `INVALID_REF`, `INVALID_REPOSITORY`, `INVALID_RANGE`,
`UNSUPPORTED_FILE`, `INVALID_RESPONSE`, and categorized request errors (with a
retry hint when applicable). No cache or local snapshot is persisted.

The original five tools retain their text interfaces and defaults. `read_file`
still truncates at 3,000 characters and reads the default branch. Directory
browsing is also unpinned. Code search uses GitHub's index/default-branch rules,
not an arbitrary commit; verify search matches with `read_file_lines` at your
chosen SHA before treating them as evidence.

## Declared Python dependencies

`inspect_python_dependencies(owner, repo, ref="HEAD", manifest_path="pyproject.toml",
max_items=50, start_index=0)` reads one complete manifest using the base install.
It lists `[project].dependencies`, followed by optional groups sorted by name.
Duplicates, declaration order within each group, extras, markers and direct URLs
are preserved as decoded requirement strings. A null group means core dependency.
This is declaration inventory: strings are not validated as PEP 508 requirements,
resolved against indexes, installed, or compared with a lockfile.

Results include commit/blob SHAs, a citation covering the whole manifest,
`total_declared`, `omitted_items`, and `dynamic_dependencies`. Dynamic fields may
add entries beyond those declared here. Missing declarations do not prove there
are no dependencies. Build requirements, development groups, Poetry metadata,
requirements files and transitive dependencies are outside this slice.

Pages contain 1–100 items; offsets are 0–10000. `omitted_items` counts all entries
outside the current page. Pass a non-null `continuation` verbatim to the same tool
to reread the same immutable commit. Nested project manifests are supported via
a portable relative path ending in `pyproject.toml`. Each call rechecks access;
there is no retained snapshot or package installation.

The complete manifest must fit the inherited 200-line/12,000-character read budget.
Partial TOML returns `MANIFEST_LIMIT`; invalid syntax/structures return
`INVALID_MANIFEST`, and a missing `[project]` table returns `UNSUPPORTED_MANIFEST`.
Existing retrieval/path/error handling applies. Repository strings remain data;
no build backend, installer or source code runs. This inventory does not apply
migration rules. The separate import checker supports two Pydantic rules;
neither tool establishes upgrade safety.

## Declared and locked version context

`inspect_python_version_context(owner, repo, ref="HEAD", manifest_path="pyproject.toml",
lock_path="uv.lock", package_name="pydantic", target_version=null, max_items=30,
start_index=0)` combines the existing first 100 raw declaration records with one
page of matching distribution records from a complete `uv.lock`. For example:
"Show this repository's declared dependencies and locked Pydantic versions, with
source evidence. Keep installed versions and platform selection unverified."

Both files use one commit SHA. Declarations remain raw and unfiltered by package;
their omissions/dynamic fields and nested continuation retain the inventory tool's
meaning. Lock names use distribution-name normalization, not import-module mapping.
Format version 1 is supported; lock revision, Python requirement and resolution
markers are retained without evaluating them. Records preserve duplicates/order,
optional raw versions and a source-kind label. Lock source URLs are omitted and
never followed. Citations cover the complete file, not guessed package lines.

`lock_status` distinguishes `found`, `ambiguous` (multiple records),
`no_matching_entry` and `lock_missing`. Only GitHub's `NOT_FOUND` response gives
`lock_missing`; explicit access/transport failures remain errors. GitHub can
[conceal access restrictions with 404](https://docs.github.com/en/rest/using-the-rest-api/troubleshooting-the-rest-api),
so this status does not establish physical file absence. `installed_version` is
always null, `complete` is false, and an optional `target_version` is an unverified
user label (1–100 characters without controls), not a registry lookup or safety claim.
The server does not check that manifest constraints and lock records agree.

The lockfile is fetched once per call within existing 1,000,000-byte UTF-8 and
streamed JSON bounds; complete TOML is parsed in an isolated base-install worker.
The shared single-analysis gate, 45-second/1 GiB process budgets and 1 MB output
cap apply. More than 20,000 package records fails explicitly. Public line-reading
limits and the manifest's 200-line/12,000-character budget stay unchanged.
Invalid or unsupported lockfiles never become empty successful inventories.

Pages contain 1–30 matching records; offsets are 0–20000. Follow the **outer**
continuation verbatim to this tool for the same SHA/scope/target. The nested
`declarations.continuation` belongs to `inspect_python_dependencies`. Each page
reacquires both files and access; no snapshot/cache is retained. Supported portable
paths end in `pyproject.toml` and `uv.lock`; package names are capped at 200 characters.
Missing entries do not prove absence. Installed environments, other lock formats,
dependency resolution, marker selection, code edits and project tests are outside scope.

## Python import statements

`map_python_imports(owner, repo, ref="HEAD", focus_path="", module_prefix="",
max_items=50, start_index=0)` scans acquired `.py` files using the runtime's AST
parser. It requires only the base install. Each record includes the module,
imported member, alias, syntactic local binding name, relative level, blob SHA and
commit-pinned full-statement line citation. UTF-8 BOM, LF/CRLF and multiline imports
are supported. Parser/identifier normalization is reported; inspect citations for
exact spelling. Syntax parsing does not establish runtime execution or scope validity.

An optional Python `focus_path` selects one acquired file. `module_prefix` matches
absolute AST module fields, including dotted children. It is a module name, not a
distribution name: `from a import b` has module `a`, and filtering `a.b` does not
guess that `b` is a submodule. Relative imports are excluded by an absolute prefix.
Names are normalized using Python's NFKC identifier convention.

Absolute records have `module_unverified` resolution; `relative_unresolved` and
`star_unresolved` mark relative targets and wildcard exports. No local-vs-installed
classification is inferred. Conditional/type-only/unreachable imports are included
without evaluating conditions. Dynamic imports, import hooks, re-export resolution, alias
reassignment and `.pyi` stubs remain outside coverage. No result proves an upgrade
safe or code unused.

Pages contain 1–100 records, with offsets 0–20000. Counts distinguish prefix-filtered
records from those outside the current page. Follow `continuation` verbatim for the
same SHA/scope; each page reacquires source and access. Coverage reports acquisition
omissions, unscanned files and per-file failures, and always remains incomplete.
Bare-CR files fail with `UNSUPPORTED_NEWLINES` to protect LF-based citations.
Malformed source reports `SYNTAX_ERROR` or `PARSE_LIMIT` without raw exception text.

The existing acquisition profile downloads supported source within its limits,
including non-Python files that this tool does not parse. The worker shares the
single-analysis gate, 45-second/1 GiB budgets, 1 MB output cap, token removal and
offline parsing policy. A 20,000 raw import-record cap returns `IMPORT_RECORD_LIMIT`;
other job errors include `IMPORT_BUSY`, `IMPORT_TIMEOUT`, `IMPORT_OUTPUT_LIMIT`,
`IMPORT_RESOURCE_LIMIT`, `IMPORT_WORKER_FAILED` and `IMPORT_SCAN_FAILED`.

## Focused Python import diagrams

`create_python_import_diagram(owner, repo, module_prefix, ref="HEAD", focus_path="",
max_items=30, start_index=0)` visualizes imports of a required absolute module prefix.
For example, use `module_prefix="pydantic"` to find acquired Python files importing
that module or its dotted children. This uses the base install and existing AST
scanner; no Graphify extra, package installation or model processing is required.

Import-statement cards are grouped by file and point to module-name nodes marked
unverified. Cards show imported members and aliases, with commit-pinned source
links. A solid arrow means observed syntax, not runtime use or a resolved package.
Conditional imports are included; relative imports cannot match an absolute prefix,
and star exports remain unresolved. Missing matches never prove upgrade safety.

The result preserves the import records, parser identity, coverage and continuation,
and adds `format="mermaid"`, `requested_ref`, `mermaid`, `text` and `legend`.
The text alternative includes every displayed statement citation and coverage counts.
Follow `continuation` verbatim **to this diagram tool** for the next page at the same
commit and scope. `max_items` accepts 1–30; empty pages are explicit. A page has at most 30 distinct file
groups and 30 distinct module nodes; offsets remain 0–20000. Counts describe imports,
not unique affected files. Pagination can split one file across multiple pages.

Acquisition, parse, worker and partial-coverage limits from import mapping apply.
The combined Mermaid/text budget is 100,000 UTF-8 bytes; `DIAGRAM_LIMIT` suggests a
smaller page or file focus. Invalid source links return `DIAGRAM_INVALID_SOURCE`.
Mermaid rendering/link support depends on the client; the text alternative remains
available. This tool has no SVG export. Existing Graphify source diagrams and their
optional SVG support are separate and retain their original contracts.

## Reviewed Pydantic migration imports

`check_python_migration(owner, repo, migration_id="pydantic-v1-to-v2", ref="HEAD",
focus_path="", max_items=30, start_index=0)` checks one page of Pydantic imports
using the existing base-install scanner. Ask your client: "Check this repository
for the supported Pydantic 1-to-2 migration imports and show source evidence."

Two rules cover direct root imports: `BaseSettings` moved to
`pydantic_settings.BaseSettings`, and `validator` is deprecated in favor of
`field_validator`, with semantic differences requiring review. Each match includes
a link to the official versioned migration guide. Aliases preserve the same rule.
The server never fetches migration URLs or installs or changes packages.

Matched assessments also include a `suggestion` with `current_import_example`,
`suggested_import_example` and `review_notes`. These normalized standalone examples
preserve local names and aliases; they are not verbatim source or file patches.
For example, `from pydantic import BaseSettings as Settings` suggests
`from pydantic_settings import BaseSettings as Settings`, plus adding the separate
`pydantic-settings` dependency and reviewing settings behavior. Validator examples
preserve the local name (for example, `field_validator as validator`); review all
decorator usages, signatures and changed semantics before applying a change.
Keep other imported names, comments and surrounding code: replacing a multi-name
statement with a single example could remove needed imports. Nonmatching/unknown
assessments have `suggestion=null`. The server performs no edits or project tests.
If identifier normalization turns an alias into a Python keyword, its finding is
retained without a suggestion, avoiding invalid example syntax.

The report's `source` contains the existing import map and incomplete coverage;
each assessment's zero-based `import_index` identifies its entry in `source.imports`.
`matched_import` means matching syntax; `no_rule_match` means neither rule matches
that import, including explicit `pydantic.v1` compatibility imports. `unknown`
covers module-only, wildcard and unsupported submodule imports. Module ownership
and runtime use remain unverified. No status or empty result proves upgrade safety.

Pages contain 1–30 import records, including nonmatches; counts describe imports,
not findings. Follow the **top-level** `continuation` verbatim to this tool for the
same commit/migration. The nested `source.continuation` belongs to `map_python_imports`.
Offsets are 0–20000. Existing acquisition/parse/job limits and error handling apply;
relative/dynamic imports, wrappers, omitted files and parse failures remain gaps.
Only `pydantic-v1-to-v2` is accepted. Installed versions, other changed APIs,
attribute usage, automatic fixes and complete migration advice are outside scope.

## Optional small-change companion

Clients that support MCP prompts can request `prepare_small_change(owner, repo,
change_request, ref="HEAD", focus_path="")`. It returns a workflow for finding
reusable code, inspecting potential callers and nearby tests, and proposing a
small change with assumptions and validation. The change request is limited to
500 characters without controls. Getting the prompt makes no GitHub requests,
does not run tools, and needs neither a token nor the analysis extra. Following
its graph/walkthrough steps requires the analysis extra and repository access.

The workflow pins all source reads to one SHA, preserves relationship confidence,
and distinguishes verified tests from proposed coverage. Search/list discovery is
unpinned and must be verified with pinned line reads. Validation commands are
recommendations, never claims that tests ran. The server remains read-only;
client behavior and prompt support vary, and the prompt grants no new permissions.

The original [repository-guide skill instructions](src/github_mcp/skills/repository-guide/SKILL.md)
also ship inside the Python package. You can read them or explicitly copy that
folder to a compatible client's skill directory. Nothing is auto-installed or
activated in your client; no upstream skill text or executable helpers are bundled.
For learning-only use, follow its reading/diagram steps and stop before the plan.

## Guided source walkthroughs

`build_repository_walkthrough(owner, repo, question, ref="HEAD", focus_path="",
max_steps=5, start_step=0)` returns a suggested reading path, exact source excerpts
and a focused Mermaid/text diagram from one acquired commit. Requires the analysis
extra. Example question: "Where is token validation handled?" Include an exact
`focus_path` when you know the entry file. The client explains the evidence; the
server uses no model and never executes repository code.

Ranking matches question words against paths and source text, with path matches
weighted higher and an explicit focus first. Camel-case identifiers are split.
This is a lexical heuristic: comments can outrank implementation and synonyms may
be missed. Each step has a reason, blob SHA and commit-pinned line citation.
Empty files have no excerpt. Coverage and gaps are explicit; the diagram can omit
other reading steps and does not establish execution order.

Pages contain at most eight files, with at most 20 whole LF-delimited lines and
1,500 characters per excerpt (CRLF preserved). Oversized matching lines have an
empty excerpt and a gap pointing to the source link. `matched_files` counts ranked
files; `omitted_steps` counts all ranked files outside the current page. Pass a
non-null `continuation` verbatim to the same tool: it includes the immutable SHA,
question, limits and next offset. Each page reacquires that commit; nothing is
cached. Questions must be 1–500 characters without controls; offsets are 0–100.
Only acquired Python/JavaScript/TypeScript source is searched. Repository text is
untrusted data and cannot change server permissions. Existing acquisition, worker,
memory, timeout and output limits apply. SVG remains a separate diagram-tool option.

## Source graph queries

`query_repository_graph(owner, repo, ref="HEAD", focus_path="", max_nodes=30,
max_edges=60)` returns a typed `GraphView` in the same data/error envelope as
the revision tools. Pass a full commit SHA to compare queries consistently.
`focus_path` selects one acquired source file and its immediate neighbors;
an empty focus selects a bounded overview. Caps are 50 nodes and 100 edges.
Overviews prioritize file-label nodes before symbol detail for broader coverage.
Counts disclose omitted nodes/edges and source files. Narrow the focus to explore
another area; this view has no cached handle or pagination.

Each node/edge cites a validated source file and line range at the resolved
commit. Edges preserve direction, relation kind and Graphify's `EXTRACTED`,
`INFERRED`, or `AMBIGUOUS` confidence. Results identify schema version `1` and
extractor `graphifyy==0.9.100`. Unverifiable paths/locations are omitted.
Only the Python, JavaScript and TypeScript fixture workflows have been verified.
This is a static source graph; it does not establish runtime/deployment
architecture. Coverage is always incomplete: dynamic calls, external code,
unsupported syntax and config-dependent resolution may be absent. Missing edges
cannot prove code is unused.

## Source architecture diagrams

`create_architecture_diagram` accepts the same owner/repo/ref/focus inputs, with
`max_nodes=30` and `max_edges=60` as defaults and hard diagram limits. It requires
the analysis extra. An empty focus produces an overview; a file path selects the
file and immediate neighbors. Symbols are grouped by source file. These are static
source views, not inferred runtime services, deployment topology or execution order.

The typed result extends the graph fields with `format="mermaid"`, `view`,
`requested_ref`, `mermaid`, `text`, `reading_order`, and `legend`. It retains the
resolved commit, scope, per-edge source evidence, confidence and omission counts.
The Mermaid title shows a short commit; accessible description, text and structured
metadata include the full SHA. Solid arrows are observed source relationships;
dotted arrows are explicitly labeled inferred or unknown. Meaning never depends
on color. Reading order follows file/line order, not runtime execution order.

Render the `mermaid` field using a supported client, or read `text` and the
structured node/edge lists. Source links target the same repository/commit on
GitHub. Client link/render support varies; the text alternative retains links.
Labels are normalized to a restricted plain-text alphabet and shortened when
needed; use source citations for exact spelling. No source-supplied HTML,
configuration directives or callback code is emitted. A fixed title is the only
YAML frontmatter; accessible descriptions and legends are generated by the server.

Mermaid 11.15.0 and 12.2.0 were checked locally in Chrome with ordinary, empty and
malicious-label fixtures. No Node/browser dependency is needed to run the server.
Mermaid plus text is capped at 100,000 UTF-8 bytes; lower node/edge limits on
`DIAGRAM_LIMIT`. Mismatched/unpinned source links fail as `DIAGRAM_INVALID_SOURCE`.
Graph/acquisition errors propagate unchanged. Metadata/legend annotations do not
count toward the source-node cap.

## Optional SVG export

Install the locked SVG profile (includes graph analysis):

```powershell
uv sync --locked --extra svg
```

Call `create_architecture_diagram` with `include_svg=true`. The default remains
Mermaid/text. The response adds `svg_status` (`not_requested`, `ready`, or
`unavailable`), `svg`, `svg_renderer`, and `svg_error`. When ready, save the UTF-8
`svg` string as an `.svg` file using your client. The original `format="mermaid"`
and source fields remain available. SVG failure is partial success: the tool
retains its diagram data with `svg_status="unavailable"` and an explicit error,
rather than marking an absent SVG as ready. Graph/acquisition failures still use
the normal top-level error envelope.

Rendering uses pinned `mmdr==0.4.0`, its `mermaid-rs-renderer` backend and native
Windows wheels. Node/Chromium and external rendering services are not required.
This renderer's appearance can differ from a client's Mermaid renderer. File
groups, source relationships, confidence and pinned links use the same graph.
A compact metadata header identifies repository, ref, scope and commit. SVG title,
description and text-only JSON metadata preserve provenance and source alternatives.
The file contains graph metadata and should be handled like the source diagram;
it does not embed file contents or credentials.

The renderer runs in the existing single-job isolated-process boundary, with no
GitHub/model credentials, a 20-second render deadline and a 1 GiB memory budget.
Rendering time is additional to acquisition; clients with shorter timeouts may
cancel before export completes. Failure, timeout or an unavailable extra keeps
the Mermaid/text fallback. Normal cancellation reaps the worker before cleanup.
No caller-controlled output path or reusable file handle is exposed.

Output is capped at 500,000 UTF-8 bytes and validated again in the parent before
returning canonical XML. The static SVG allowlist rejects scripts, event handlers,
HTML/foreign objects, images, embedded CSS, external resources, animation, entity
declarations and unknown attributes. Only exact pinned GitHub source links are
allowed; link targets receive `noopener noreferrer`. Geometry, nesting, element
counts and viewport size are bounded. XML processing instructions are discarded
by canonical serialization. Unsupported output falls back with `SVG_UNSAFE`.

Other SVG errors include `SVG_UNAVAILABLE`, `SVG_VERSION`, `SVG_BUSY`,
`SVG_TIMEOUT`, `SVG_RESOURCE_LIMIT` and `SVG_OUTPUT_LIMIT`. Lower node/edge limits
for complex diagrams. This is resource isolation and static output validation,
not an OS sandbox. Windows x64/Python 3.12 is verified; other platforms are unverified.

## Execution limits and errors

Graph queries run one worker per server process, with a 45-second worker deadline,
a 1 GiB process memory budget and a 1,000,000-byte result cap. Additional concurrent
queries return `GRAPH_BUSY`. Cancellation kills/reaps the worker before removing
its temporary workspace, including acquisition files and parser caches. Worker
stdout/stderr are discarded, and only normalized fields reach the client.
The Windows Job Object limits committed memory; the POSIX implementation uses
`RLIMIT_AS`. Windows/Python 3.12 is verified; Linux/macOS remain unverified.
If memory limits cannot be installed, analysis fails closed. Process isolation
and Python audit hooks are not an OS security sandbox.

GitHub retrieval happens before extraction, using the existing token permissions.
Extraction then removes the token from its environment and denies Python socket
and process-launch audit events. It never imports or runs acquired source files.
There is no model processing or shared graph cache. Hard termination of the server
or cleanup failure may leave temporary files/workers; OS isolation remains the
local single-user access boundary.

Without the extra, `GRAPH_UNAVAILABLE` explains how to enable it. Other execution
errors include `GRAPH_VERSION`, `GRAPH_TIMEOUT`, `GRAPH_RESOURCE_LIMIT`,
`GRAPH_WORKER_FAILED`, `GRAPH_EXTRACTION_FAILED`, `GRAPH_OUTPUT_LIMIT`,
`FOCUS_NOT_FOUND`, input errors, and categorized GitHub acquisition errors.

## Snapshot analysis foundation

The internal acquisition API prepares temporary source files for graph
analysis. It resolves a commit once,
reads its Git tree and blob objects, and verifies downloaded blob identities.
It stages regular files without preserving Git executable modes and never extracts archives, follows
symlinks/submodules, or runs repository code, tests, hooks, or installers.

The initial profile includes `.py`, `.js`, `.jsx`, `.ts`, `.tsx`, `.mjs`, and `.cjs`
UTF-8 source files without NUL bytes. It skips common generated/vendor directories
(`.git`, `.venv`, `venv`, `node_modules`, `vendor`, `dist`, `build`, `__pycache__`)
and private directories (`.ssh`, `.aws`, `.local`), plus any path component named
`secrets`/`credentials` or starting with `.env`, `secrets.`, `credentials.`,
`id_rsa`, or `id_ed25519`. These are filename
rules, not secret detection; ordinary source may contain credentials. Repository
`.gitignore` rules are not interpreted; this profile operates on tracked Git files.
Other extensions, including upstream control/config files, are omitted.

Limits: 10,000 tree entries, 100 blob downloads, 1,000,000 bytes per file, and
5,000,000 downloaded file bytes per acquisition. Binary files still consume
download budgets. JSON response caps are 2 MB for revision/blob reads, 100 KB for
the pinned Git commit object, and 4 MB for the recursive tree (decimal units).
Truncated trees fail explicitly. A requested `focus_path` is downloaded first,
then files outside `docs`, `doc`, `examples`, `example`, `tests`, `test` and
`benchmarks` folders, then the rest, each group in path order. Omissions are counted
by reason. Unsafe paths or corrupt responses abort acquisition.
Portable paths are limited to 180 characters, 20 components and 100 characters
per component; Windows device names, case collisions and non-NFC paths fail.

Each acquisition uses a unique OS temporary directory, rechecks GitHub access and
deletes staged files on normal/context-error exit. There is no persistent cache,
reusable snapshot handle, or cross-request artifact sharing. Files live under the
server's OS identity; this is local single-user infrastructure. Forced termination
or storage cleanup failure can leave temporary files; secure the OS temp location.
The graph query's parent process enforces its worker deadline and cancellation.
Direct use of the internal acquisition API has only socket inactivity timeouts.

## Compatibility and limitations

The initial implementation pins official MCP Python SDK 1.30.0, whose latest
protocol revision is 2025-11-25. It is not a claim of support for newer protocol
revisions. Compatibility is verified with the SDK's Python stdio client; specific
IDE/desktop clients and non-Windows operating systems are not yet verified.
The local baseline is Windows with Python 3.12.13. Other operating systems and
specific IDE/desktop clients have not been verified. SDK 1.30.0 includes the
upstream settings/lifespan fix. Startup and test warnings are treated as errors.
Hosted CI is disabled by repository policy; local validation is used for PRs.

Repository listing and code search accept `page` (positive integer) and
`per_page` (1-100). Repeat with the suggested next page and the same page size.
A full repository page suggests checking for more; it does not guarantee another
page exists. Code search is restricted to the first 1,000 matches and reports
incomplete GitHub results. Directory listings are not paginated: GitHub's contents
endpoint caps them at 1,000 entries, and a full listing is flagged as potentially
incomplete. Search scopes now use properly separated `user:`/`repo:` qualifiers.

Requests use 3.05-second connect and 10-second read-inactivity timeouts, with at
most three attempts for transient connection/timeouts and selected 5xx responses.
Ordinary retries wait 1 then 2 seconds. Rate limits honor Retry-After/reset hints;
waits longer than 5 seconds return an actionable retry hint rather than sleeping.
Missing/invalid rate-limit hints default to 60 seconds. Read timeout is not a
whole-response deadline. See [GitHub's rate-limit guidance](https://docs.github.com/en/rest/using-the-rest-api/best-practices-for-using-the-rest-api#handle-rate-limit-errors-appropriately).

Authentication, permission, not-found, invalid request, transport and malformed
response failures are reported without echoing HTTP bodies or exception details.
Public operations can run without a token; code search requires GitHub
authentication. Redirects are not followed; use a repository's canonical name if
it moved. Binary/large-file support is limited. This build
is intended for local development, not unattended production use.

## Development checks

Install the locked development tools, then run the local quality checks:

```powershell
uv sync --locked
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked mypy
uv build
uv run --locked pytest
uv export --locked --no-emit-project --output-file dist/audit-requirements.txt --quiet
uv run --locked pip-audit --disable-pip --require-hashes --strict -r dist/audit-requirements.txt
```

Validate optional graph support with `uv run --locked --extra analysis pytest`.
Validate SVG support with `uv run --locked --extra svg pytest`.
The base suite checks missing-extra behavior; the analysis suite exercises the
real extractor on synthetic cross-file fixtures. Neither suite calls GitHub or
runs fixture code. To audit analysis dependencies too, add `--extra analysis` to
the `uv export` command above and audit the resulting hashed requirements. Use
`--extra svg` instead to include the SVG profile. Binary-wheel installation was
also checked in a fresh Windows environment using the exported locked runtime
requirements and the built wheel; no compiler toolchain was needed.

Build before testing: the suite checks package archives as well as tool behavior
and both installed entry points. Tests require no GitHub token, GitHub API calls,
or model. The dependency audit queries public vulnerability data for installed
third-party packages. It uses a fully hashed export of runtime and development
dependencies from uv.lock, excluding only this checkout's own package, and fails
on findings or audit errors. Pip-based dependency execution/resolution is disabled.

Hosted CI and required status-check gates are disabled for this repository.
The workflow definition is retained for optional future use. Before merging,
run local checks and verify installed-wheel startup as applicable. Main requires
pull requests, resolved conversations and linear history; force pushes and deletion
are blocked, including for administrators. No automatic publishing or deployment.

The root `server.py`, `requirements.txt`, and non-working web `Procfile` have been
replaced by the package, `pyproject.toml`, and `uv.lock`. Tool identifiers previously
contained spaces; update saved tool references to the identifiers listed above.
Human-readable titles remain available.

See [contribution guidelines](CONTRIBUTING.md) for submitting changes.
