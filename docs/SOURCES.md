# Sources

Clean-room record for den. Git implementation files were never opened. The
oracle builder invokes `make` on the verified tarball; only documentation is
extracted for reading. No other Git implementation was consulted. The prose
below is original, not copied from the references. Raw AsciiDoc is from the
same signed Git 2.56.0 tarball pinned in `den-oracle.toml`.

## Everyday porcelain references (den#64)

Read versioned Git v2.56.0 documentation only, under
`https://raw.githubusercontent.com/git/git/v2.56.0/Documentation/`:

- `git-status.adoc`: Description, branch/ahead-behind options, short and
  porcelain-v1/v2 formats, branch headers, background refresh and untracked
  performance. Conflict advice text is a black-box output question.
- `git-branch.adoc`: listing modes, remote/all listings, verbose/double-verbose
  relationship displays and upstream configuration.
- `git-config.adoc`: list, name-only, show-origin, show-scope, Files and Scopes;
  `config/core.adoc`, core.checkStat and core.trustctime defaults.
- `git-clone.adoc`: local/no-local, no-hardlinks, local-path safety and copying;
  `git-fetch.adoc`, configured remote-tracking branches, refspecs and output;
  `urls.adoc`, `urls-remotes.adoc` and `pull-fetch-param.adoc` for local paths
  and remote-name disambiguation.
- `git-show.adoc` and `git-diff.adoc`, diff formatting; the included
  `diff-generate-patch.adoc` combined headers, columns and ranges, and
  `diff-options.adoc` combined versus dense-combined hunk selection.

No implementation source was read. The existing own object/header, refs,
index/stat, worktree and diff boundaries are the implementation references.
Performance fixtures are deterministic generated inputs, not user repositories.
Their copied inode/ctime mismatch and explicitly refreshed stat cache are
retained separately; `cp -a` is not assumed to preserve inode or ctime.

The status fast path cites published pages by URL only:
gitformat-index(5) (`https://git-scm.com/docs/gitformat-index`), Cache tree,
for valid and invalidated records; and Git's racy-git notes
(`https://git-scm.com/docs/racy-git`), cited by URL, not re-read, for the rule
that an entry cached at or after the index file's mtime is content-checked.
den compares all ten stat words and treats an unknown index time as racy, so
it reads at least what that rule requires. The SHA-1 block restructuring
follows FIPS 180-4 §6.1.2, as the vendored header says.

## Daily-use references (den#56)

Read published Git documentation at `https://git-scm.com/docs/` before
implementation: git-config(1), writing options, legacy set/add/unset/unset-all/
replace-all, Files, Scopes, exit codes and configuration Syntax (section names,
subsections, quotes, escapes and continuations); git-log(1), decoration modes,
log.decorate and terminal-only auto; git-commit(1), deterministic date forms.
Git v2.56.0 `Documentation/rev-list-options.adoc` supplies the documented
original-zone versus local-zone display semantics. The missing-database UTC
fallback and decoration ordering/colour are black-box questions for the pinned
executable, not algorithms attributed to the manuals. No Git implementation
source was read. Existing-file symlink targets, hardlink observers, creation
modes and missing-file behavior were separately measured on the pinned binary;
they are not claims about Git's internal write algorithm.

## Housekeeping and validator (den#37)

Consulted versioned Git v2.56.0 documentation only, under
`https://raw.githubusercontent.com/git/git/v2.56.0/Documentation/`:

- `git-repack.adoc`: description, incremental versus all-object selection,
  `-a`, `-A`, `-d`, `-k`, quiet, server-info, keep and cruft options.
- `git-gc.adoc`: description, options, expiry, aggressive mode and concurrency
  notes. GC's ref/reflog/expiry/commit-graph effects are not repack effects;
  unimplemented policy remains a named refusal rather than an approximation.
- `git-prune-packed.adoc`: entire command page, dry-run and quiet behavior.
- `git-fsck.adoc`: root selection, full validation, reflogs, dangling objects,
  extracted diagnostics and commit-graph/configuration controls.
- `git-commit-graph.adoc`: verify, split chains, progress, object directories
  and configuration; `gitformat-commit-graph.adoc`: header, chunk lookup,
  required OIDF/OIDL/CDAT, parent/EDGE encoding, generation-v2 overflow,
  optional Bloom/base chunks and trailer. Split/Bloom/unknown chunks refuse.

The 52 initial observations (kept in the history at commit 3281f37) retain complete
process outputs, status and before/after file/mode state. Further independent
validator captures establish exact error text/exit bits; documentation did not
supply an implementation or diagnostic-order algorithm. Multiple dangling order
changed between loose, packed and duplicate storage. For den#319, a field
Git 2.50.1 run of `tools/fsck-tips.py` gave four different orders for the
same 80 tips held loose, in one pack, in a reversed pack and both loose and
packed. Only generated inputs and command output were used. Den orders by
object name rather than guessing an undocumented traversal. Prune
packed dry-run preserves directory enumeration order within each ascending hex
prefix; two copied directories can differ physically, so read-only parity uses
one shared immutable physical fixture rather than sorting either output.

Implementation references are den's existing object/header/tree, index TREE,
refs/reflog, pack reader/writer and shared delta encoder only. The signed oracle
installation was copied read-only from the pack-writing work's clone into a fresh
clone, then verified
through `tools/fetch-oracle` and the unchanged executable digest. No Git/libgit2,
other VCS, library or codec implementation source was opened. No production Git,
shell or Python dependency was introduced. Pack representation remains R4c;
every actual process retains a complete state capture and object batches retain
strict framing, identity and byte comparisons.

## Pack writing and inspection (den#34; historical scope)

Read versioned Git v2.56.0 documentation only, from
`https://raw.githubusercontent.com/git/git/v2.56.0/Documentation/`:

- `gitformat-pack.adoc`: Checksums and object IDs; pack header, entry types,
  size and OFS distance encodings; delta instructions; idx-v1 trailers and the
  complete idx-v2 layout. Pack `.idx` is specified here, not by the worktree
  `gitformat-index` page. No reader format was changed.
- `git-pack-objects.adoc`: Synopsis, Description, base-name and stdin objects,
  delta-base/window/depth defaults, compression, no-reuse, keep, cruft, thin and
  stdout/transport boundaries. The measured writer uses one original diff-work delta
  encoder, not Git's heuristics.
- `git-verify-pack.adoc` and `git-count-objects.adoc`: entire command pages,
  options and output descriptions. The binary establishes singular/plural
  histogram text, physical listing order, delta instruction sizes and empty-pack
  output. Full-stat word 8 supplies allocated 512-byte blocks; no allocation
  estimate is substituted for unavailable host metadata.
- `git-cat-file.adoc`: `--batch`, `--batch-all-objects` and BATCH OUTPUT,
  including exact object header/body/newline framing and missing-object replies.
  The performance follow-up batches read-only exchanges, not object comparisons:
  every requested OID, type, size and body is checked, with canonical SHA-1
  recomputed and malformed/truncated/reordered/extra replies rejected.
- `git-fsck.adoc`: Synopsis, Description, Options, Discussion, Extracted
  Diagnostics and Environment. Commit-graph validation, complex corruption
  diagnostics and multiple dangling-tip ordering were outside this initial
  scope. For current listing behavior see the housekeeping section above.
- `git-repack.adoc`: Description, `-a`/`-A`/`-d`, keep/cruft and window/depth
  options; `git-gc.adoc`: Description, Options, Aggressive and Notes. These
  housekeeping and expiry policies remain named refusals; publication never
  prunes loose objects.

The existing den codec, SHA-1, object parsers, raw identity, refs, index and
reflog APIs are the only implementation references. The pack reader is unchanged.
No Git, libgit2, external VCS or codec implementation source was read. The signed
oracle was built through `tools/fetch-oracle` at `/work/den`, not opened as source;
each harness asserts its full c4848492… executable digest. Python's stdlib hash
and the pinned Git are independent test oracles only, never runtime dependencies.

R4c proof keeps full process and file/mode captures while checking Git reads of
all objects and per-fixture pack size. Other existing packs are removed only
from the test copy after publication, so a duplicate cannot mask a corrupt new
pack. Complete snapshots use a content-addressed byte store with state references;
no repository path is excluded. Native/release fixtures include the pack-reading and
stash-and-notes corpora, den-origin history, corruption with loose duplicates still present,
publication failures and a measured fifty-link chain in both delta modes.
Read-only batches retain complete stdout/stderr/status and before/after repository
file/mode state for each actual process. The importing client's batch mode still
calls the unchanged transparent reader once per OID, reclaiming each object's
scratch; there is no checksum cache or weakened object validation. The original
single-object client mode remains covered by the pack-reading interop. Phase timings separate
writer/read-back subprocesses from snapshot hashing and capture serialization;
the 1,002-object fixtures remain intact.

## Stash and notes (den#32)

Read only versioned Git v2.56.0 documentation before implementation:

- `Documentation/git-stash.adoc`: Synopsis, Description, Commands (push, save,
  list, show, pop, apply, branch, clear, drop, create, store, export, import),
  Options, Discussion (the W/I/H ancestry graph), Examples and Exit Status.
- `Documentation/git-notes.adoc`: Synopsis, Description, Subcommands, Options,
  Discussion (permitted fan-out pathnames, notes commits), Notes Merge
  Strategies, Examples, Configuration and Environment.
- `Documentation/config/stash.adoc` and `Documentation/config/notes.adoc`;
  `Documentation/pretty-options.adoc`, `--notes`/`--no-notes`.
- URLs use `https://raw.githubusercontent.com/git/git/v2.56.0/` followed by
  those documentation paths; the files' SHA-256 are 857d4544… (git-stash) and
  9f3a7c10… (git-notes). No implementation link was followed. No new
  gitformat-* or gitprotocol-* parser was introduced.

The pages do not specify the stash message bytes (W carries no final LF, I
does), the refresh-before-checks order, ORIG_HEAD and HEAD's same-OID reset
record, the zero-stat entries apply leaves, the drop rewrite of the following
record, the loose `refs/stash` written on a kept value, the lock diagnostics or
the notes write fan-out: each was measured on the pinned executable
(`tools/stash-notes-measure.py`, its observations kept in the history at
commit 3281f37, oracle-only, not parity) and is then compared exactly by `tools/stash-test.py`.
The fan-out rule was inferred from five independent thresholds (61, 66, 71, 77,
78 notes) that it predicts exactly, and the depth beyond two-hex directories is
refused rather than extrapolated.

Only den's own revision, raw object/tree/commit, packed-store, index
transaction, worktree transition, merge plan, rename, diff CLI, ref and reflog
APIs supplied implementation boundaries. The oracle was built afresh through
`tools/fetch-oracle` at `/work/den` and its c4848492… digest asserted before
every observation. Git source was built, never opened. No Git, libgit2 or other
VCS implementation source was read; no production subprocess or new dependency.

## Blame attribution (den#30)

Read only versioned Git v2.56.0 documentation before implementation:

- `Documentation/git-blame.adoc`: Synopsis, Description, Options, Specifying
  Ranges, Porcelain Format, Incremental Output, Mapping Authors and Configuration.
- `Documentation/blame-options.adoc`: line ranges, boundaries, root, dates,
  first-parent/reverse traversal, porcelain/line-porcelain, moved/copied lines,
  ignored revisions, alternate contents and display options.
- `Documentation/line-range-format.adoc`: absolute endpoints, signed end
  offsets, regex search anchoring and function-name range semantics.
- `Documentation/config/blame.adoc`: boundary/root, dates, email, coloring,
  ignore-revision files and ignored/unblamable markers. Unsupported controls are
  refused, not silently ignored.
- URLs use `https://raw.githubusercontent.com/git/git/v2.56.0/` followed by
  those documentation paths. No implementation link was followed. No new
  gitformat-* or gitprotocol-* parser was introduced.

Only den's own revision, raw commit/object/path, packed-store, line/Myers/diff,
rename-pairing, date and quoting APIs supplied implementation boundaries. The
oracle was built afresh through `tools/fetch-oracle` at `/work/den` and its full
c4848492… executable digest asserted before every observation. Git source was
built, never opened. No Git/libgit2/VCS/matcher source was read and no production
subprocess or new dependency was added.

`tools/blame-test.py` independently creates raw commits, ordered merges, exact
and edited renames, raw-byte paths/content, generated unique-line histories and
reuses ten original corpus fixtures used by the pack-reading work. Complete stdout/stderr/status
and immutable file/symlink/directory-mode state are compared on loose and packed
copies. Retained reds corrected ordinary final-LF identity and whole-file-equal
second-parent priority; oracle expectations were not altered. Repetition and
reordering heuristics remain explicit non-parity refusals.

## Git documentation consulted

| Page | Sections read and used |
|---|---|
| gitrepository-layout(5) | Description; objects, refs, HEAD, config, hooks, index, info, logs, worktrees; included technical/repository-version.adoc, Versions 0 and 1 |
| gitformat-index(5) | File header; Index entry; Extensions (all named subsections, including sparse directory entries) |
| gitformat-pack(5) | Checksums and object IDs; pack files, Object types/encoding, Size encoding, Deltified representation and instructions; idx v1/v2; rev and mtimes introductions |
| gitformat-commit-graph(5) | Description; header, chunk lookup/data, trailer and historical notes |
| gitformat-bundle(5) | Format, Semantics, Capabilities |
| gitformat-loose(5) | Loose objects; loose-object mapping (deferred) |
| gitformat-signature(5) | Description; Tag signatures; Commit signatures; Mergetag signatures introduction |
| gitprotocol-common(5) | ABNF notation, reference-name restrictions, pkt-line format |
| gitprotocol-v2(5) | Packet-line framing; Initial Client Request and transports; Capability Advertisement; Command Request; agent; ls-refs; fetch request and response; server-option; object-format; session-id |
| gitprotocol-pack(5) | Description; pkt-line; Transports; Extra Parameters; Git/SSH transports; Packfile Negotiation (want/have, shallow, ACK); Packfile transfer; push command grammar, Report Status |
| gitprotocol-capabilities(5) | Description (v0/v1); multi_ack, multi_ack_detailed, no-done, thin-pack, side-band/64k, ofs-delta, agent, object-format, symref, shallow/deepen, no-progress, include-tag, report-status and report-status-v2 |
| git-config(1) | Configuration file via config.adoc: Syntax, Includes, Conditional includes |
| gitignore(5) | Description/precedence, Pattern Format, Configuration, Notes, Examples |
| gitrevisions(7) | Included revisions.adoc: Specifying Revisions, Specifying Ranges, exclusions, two/three-dot ranges and parent shorthands |
| githooks(5) | Description; applypatch hooks; pre-commit, pre-merge-commit, prepare-commit-msg; all hooks deferred |
| Git user manual | The Object Database: Commit Object, Tree Object, Blob Object, Tag Object; Object storage format. The following source-code overview was NOT read. |
| git-mktree(1) | Description, Options (ordering is normalized by the oracle) |
| git-commit-tree(1) | Description, Options, Commit Information; included date-formats.adoc and i18n.adoc |
| git-mktag(1) | Description, Options, Tag Format |

Nineteen Git pages/manuals plus their named includes. These are the consulted
sections, not a claim to have read every line of every manual page. Porcelain
examples are black-box measurements, not prose-derived goldens.

## Specifications

- RFC 1950, https://www.rfc-editor.org/rfc/rfc1950 : sections 2.1–2.3,
  especially CMF/FLG, dictionary flag, Adler-32 and rejection requirements.
  Section 5's checksum security note. No implementation linked there read.
- RFC 1951, https://www.rfc-editor.org/rfc/rfc1951 : sections 3.1/3.1.1,
  3.2.1–3.2.7: bit packing, canonical Huffman code assignment (section 3.2.2,
  used for the two-level lookup table inflater), block types, stored lengths,
  literal/length and distance codes, fixed and dynamic trees. No codec
  implementation source (zlib, miniz, libdeflate, zlib-ng or other) was read.
- FIPS 180-4 sections 4–6 are the normative provenance of the org-own SHA
  implementation. This lane inherited its standard-answer vectors from
  boreutils' checksum tests; it did not independently read the FIPS PDF.
  A later algorithm change must consult the primary specification directly.

## Organisation-owned references

- Project directives and the language contributor guide: clean-room boundaries,
  milestones, reporting and checked-machine commands. Internal directive paths
  are not part of the public source record.
- aspen `476edee3`, `tools/{lib-toolchain.sh,fetch-toolchain,build,check-fmt}`,
  `ci/{tiers.py,tiers-test.py,nightly-red.sh}` and workflow: scaffold shape.
  The local aspen checkout was initially `5f99a37`, whose scaffold had been
  reduced; scent's preserved tools supplied the build scripts.
- scent `b6f63a4`, toolchain/oracle TOML, `tools/{fetch-toolchain,lib-toolchain.sh,
  lib-toml.sh,build,check-fmt,check-test,in-container,mkscent,oracle-review.py}`,
  `ci/oracle.Containerfile`, CLI and manifest, packaging formula and PKGBUILD.
  Adapted files name the own-code origin in their headers.
- scent `bc3be25`, `ci/oracle-image`, and trash `9641ddc`, `tools/in-container`:
  the shape of `tools/oracle-image` (a cached image or a bounded build, and the
  image held to a package lock).
- lope `bc388673`, `packaging/{lope.rb,PKGBUILD}`: draft packaging shape.
- boreutils `f87dc76`, `src/checksum/{sha.lu,digest.lu}`: SHA-1 round function
  vendored and streaming adapter narrowed to SHA-1. The requested `575dc7b`
  predates these files (a proposed correction).
- wolf-std `2386522e`, `std/{fs/fs,net/net,process/process,time/time,time/local,
  term/term,x/tls/client/client,x/tls/cert/cert,x/crypto/sha2/sha2}.lu`:
  public signatures, relevant bodies and contracts, not third-party source.
- wolf-lang `cf0c13d3`, `spec/11-os.md`, clauses os.proc.fds, os.fs.open,
  os.fs.lock, os.fs.fstat.record and the builtin synopsis.
- muzzle README and `docs/LEDGER.md`: read only; no dependency taken.
- Deflate-name census in wolf-std, lobo, pax and boreutils: exact revisions,
  search expression and matches kept in the history at commit 3281f37.

## Verification services and black boxes

- GitHub release API for wolf v0.2.35 and lupin v0.1.56: two independent reads
  per release, raw responses in the evidence directory.
- kernel.org Git tarball/signature; Ubuntu keyserver public maintainer key.
  The exact key bytes are vendored because keyserver responses can reorder
  signatures. Fingerprints and every digest are pinned; a cryptographically
  valid signature is not a claim of a Web-of-Trust certification.
- Git 2.56.0 CLI; Python stdlib zlib (container zlib 1.3) as a compression
  black box; OpenSSL CLI as a TLS server; system trust roots as data only.

## Codec derivation (den#4)

- RFC 1950 §§2.1–2.3 read fully: byte order, CMF/FLG/FCHECK,
  FDICT refusal, Adler-32 recurrence and compliance. Adler is derived from
  the two modular sums in §2.2, not the appendix's sample C (not read).
- RFC 1951 §§3.1–3.2.7 read fully, including §3.2.2 canonical-code
  ordering and §3.2.7's single-symbol/empty distance cases. Tables and
  algorithms are original implementations of the stated format, not copies
  of the RFC's sample routines or of any codec implementation.
- FIPS 180-4 §§4.1.1, 5.1.1, 5.2.1, 5.3.1 and 6.1.1–6.1.2 read from
  https://nvlpubs.nist.gov/nistpubs/FIPS/NIST.FIPS.180-4.pdf for the inherited
  SHA-1 object's framing and known-answer tests; no hash algorithm change.
- Git gitformat-pack(5), pack header, entries, object/size encoding and
  deltified representation; Pro Git 2nd edition §10.2, Object Storage:
  https://git-scm.com/docs/gitformat-pack and
  https://git-scm.com/book/en/v2/Git-Internals-Git-Objects.
- Python zlib and the pinned Git are independent black-box test oracles only.
  No zlib, miniz, libdeflate, zlib-ng, Git or other codec/VCS implementation
  source was consulted; no external codec is linked or invoked by den.

## Object store derivation (den#6)

Primary documentation read before implementation, Git v2.56.0 documentation
only (raw.githubusercontent.com/git/git/v2.56.0/Documentation):

- gitrepository-layout(5), Description and named entries, including gitfiles;
  technical/repository-version.adoc, Versions 0 and 1.
- gitformat-loose(5), Loose objects and Loose object mapping (mapping deferred).
- git-init(1), Description, Options, Template Directory; empty-template policy.
- git-hash-object(1), Description and Options; git-cat-file(1), Description,
  Options, Output and Batch Output (batch deferred).
- git-mktree(1), Description and Options; git-write-tree(1), Description and
  Options; gitformat-index(5), File header, Index entry and Cache tree extension.
- git-commit-tree(1), Description, Options, Commit Information; date-formats.adoc
  and i18n.adoc in full. git-mktag(1), Description, Options and Tag Format.
- gitformat-signature(5), Description, Tag signatures, Commit signatures and
  Mergetag signatures: SP-prefixed continuation lines, not signature checking.
- Git user manual, The Object Database (commit/tree/blob/tag) and Object storage
  format only; no source-code overview consulted.
- Pro Git 2nd edition §10.2, Git Objects, Tree Objects, Commit Objects, Object
  Storage, https://git-scm.com/book/en/v2/Git-Internals-Git-Objects; read the
  documentation, did not copy its illustrative Ruby.
- FIPS 180-4 §§4.1.1, 5.1.1, 5.2.1, 5.3.1, 6.1.1–6.1.2, printed pages
  10, 13–14, 18–20; https://nvlpubs.nist.gov/nistpubs/FIPS/NIST.FIPS.180-4.pdf.
  SHA-1 implementation remains den's merged, provenance-marked hash module.

## Index and worktree derivation (den#11)

Primary references are Git v2.56.0 Documentation, read as documentation only:

- git-config(1), get, Files, Scopes and Environment; config.adoc, Syntax,
  Includes and Values. Sections/subsections, implicit booleans, quoting,
  escapes, continuations and precedence are checked against the binary.
- gitformat-index(5), File header, Index entry, Cache tree, Resolve undo,
  Split index, Untracked cache, File System Monitor cache, End of Index Entry,
  Index Entry Offset Table and Sparse Directory Entries.
- gitignore(5), Description, Pattern Format, Configuration, Notes, Examples;
  git-check-ignore(1), Options, Output and Exit Status. The two documented
  contradictions and their exact binary witnesses are retained in FORMATS.
- git-add(1), Description and Options; git-rm(1), Description, Options and
  Examples; git-mv(1), Description and Options; git-status(1), Description,
  Options, Output (short/porcelain v1), Configuration and Background Refresh.
- git-commit(1), Description, Options, Commit Information, Files and Hooks;
  date-formats.adoc in full; config/core.adoc, core.commentChar/commentString.
- git-restore(1), Description, Options and Examples.
- The inherited oid/repository/object/hash/zlib modules and their API clients
  are the only implementation references; no external VCS implementation,
  sample hook or template source was read. The full-stat and nofollow contracts
  were checked in wolf-lang cf0c13d spec/11-os.md and bundled wolf-std 2386522e.
  Current std wrappers are not assumed present in that pinned bundle.
- githooks(5), Description only: executable hooks, default hooks directory,
  core.hooksPath and working directory; no sample hooks/templates consulted.
- gitrevisions(7), included revisions.adoc, HEAD definition and @ shorthand only.
- Pro Git 2nd edition, section 2.2, Recording Changes to the Repository:
  Checking the Status of Your Files, Short Status, Staging Modified Files,
  Ignoring Files, Committing Your Changes, Skipping the Staging Area,
  Removing Files and Moving Files; https://git-scm.com/book/en/v2/Git-Basics-Recording-Changes-to-the-Repository.


## Similarity derivation and diff experiment (den#12)

- Git v2.56.0 documentation only: git-diff(1), synopsis and endpoint forms;
  diff-format.adoc, raw and other formats; diff-generate-patch.adoc, extended
  headers and unified patches; diff-options.adoc, context, indent heuristic,
  stat widths, binary/full-index and rename/copy options; gitdiffcore(7), chain
  of operation and rename/copy candidate stages. These pages do not specify
  the fingerprint recurrence or projection constants; those were measured.
- Myers, *An O(ND) Difference Algorithm and Its Variations*, sections 1–3,
  especially the edit graph, Figure 2 and trace recovery; original paper at
  https://neil.fraser.name/writing/diff/myers.pdf. No diff library source or
  Git implementation was consulted. The experiment uses the paper's greedy
  method and original boundary-compaction hypotheses, not Git heuristics.
- The six index-and-worktree black-box reports supply 1,510 pairs. An explicit search of
  348 rolling-fingerprint models fits 1,157 small witnesses, then tests the
  complete corpus. Only 64-bit left rotation by seven with addition restricted
  to the low 32-bit word agrees on every inherited pair.
- Fresh pinned-Git threshold probes isolate 24 unequal 64-byte pairs that
  collide after projection despite distinct full fingerprints. Each query is
  retained. Searching both word orders, three arithmetic widths and all
  coefficients 0–65,535 against 16 pairs leaves one model: low + 97 * high,
  truncated to 32 bits, modulo 107,927. The other eight pairs validate it.
  Scripts, source/input hashes, observations and rejected candidates are in
  tools/rename-{fingerprint,collision,projection}-measure.py and the evidence.
- A documentation discrepancy remains for review: diff-generate-patch.adoc
  says 100-percent similarity is reserved for equal files, but the retained
  unequal repeated-byte and isolated-collision witnesses report R100. The
  implementation follows the measured content score, not that identity claim.
  This is a proposed documentation correction, not an upstream submission.


## Diff integration references (den#12, continued)

- Git v2.56.0 glossary-content.adoc, pathspec: literal, top, icase, glob,
  exclude and the attribute boundary; original byte-DP adapter, not another
  matcher's source. Git config/diff.adoc, diff.autoRefreshIndex and diff stat
  controls. The refresh side effect was measured on copied/stale indices,
  including disabled refresh, foreign locks, paths, quiet and cached forms.
- Git revisions.adoc, first-parent tilde and selected-parent caret notation;
  the endpoint adapter is bounded and does not implement ranges or a walk.
- Binary delta instructions use gitformat-pack(5); the envelope and base85
  alphabet/framing were measured against pinned Git. Existing own zlib code
  supplies level-1 deflate. Python stdlib zlib/base64 are independent test
  decoders/oracles, not implementation references or runtime dependencies.
- Pairing measurements include exact/type/basename precedence, four-candidate
  destination shortlists, slot-order ties and unused-source-before-copy
  assignment. Preserved disagreement logs drove general corrections; no
  fixture-specific pairing exceptions were introduced.
- No Git, libgit2, other VCS, diff library or external codec source was read.
  Two fresh release-metadata reads were kept (in the history at commit 3281f37); no
  compiler, std, archive or oracle pin changed.
- The pinned wolf-std `term/term.lu` size contract and its `os_term_size`
  wrapper were read for stat-width defaults. The command queries the builtin
  directly, without importing foreground-process operations or adding an exec
  capability. Private-PTY and COLUMNS tests use only terminals they create.


## History walking and presentation (den#17)

Read from the pinned Git 2.56.0 tarball's Documentation directory only:

- git-log(1), Synopsis, Description, Options, revision/path arguments and Diff
  Formatting (default merge-patch suppression).
- git-show(1), Synopsis, Description, Options, Diff Formatting and Examples:
  object-kind display and dense-combined merge semantics.
- pretty-formats.adoc, introduction, merge-parent line, oneline, short, medium,
  full and fuller formats. Custom format placeholders were not implemented.
- rev-list-options.adoc, Commit Limiting (max-count and skip), Commit Ordering
  (default, date/author-date/topological ordering, reverse), and --date formats.
- Existing own object/header, commit human/reflog subjects, worktree HEAD and
  diff consumer APIs. No new gitformat-* or gitprotocol-* format was introduced;
  the inherited parsers and their cited format documentation remain the source
  of raw object validation.

`tools/history-measure.py` retains black-box whitespace, timezone, empty-message,
NUL, ordered-parent and tag/tree observations. `tools/history-test.py` constructs
raw commits independently through the pinned executable, including tied/skewed
DAG clocks, without loading any Git implementation source. Native/release
results bind complete stdout/stderr/status and immutable repository/worktree
state. Non-ASCII tab widths are refused, not guessed; combined merge diffs
followed in den#64 (`src/diff/combined.lu`).

## Refs and branch transitions (den#20)

Git v2.56.0 documentation pages read from the versioned Documentation URLs;
only documentation was opened, never implementation files:

- gitrepository-layout(5), Description: refs, packed-refs, HEAD and logs.
- git-check-ref-format(1), Description and Options: full refname restrictions
  and the stricter branch-name edge.
- git-pack-refs(1), Description: packed fallback and loose writes after packing.
- git-update-ref(1), Description, transaction commands and Logging Updates:
  expected old OIDs, exclusive preparation and reflog fields.
- git-symbolic-ref(1), Description, Options and Notes: textual symbolic refs,
  dereferencing and detached HEAD.
- git-branch(1), Description and Options: create/force/delete/rename, listing,
  safety and reflog behavior. Tracking remains outside this lane's surface.
- git-tag(1), Description, Options and Files: lightweight versus annotated
  objects, message cleanup, force/delete, optional reflogs and editor boundary.
- git-switch(1), Description and Options: transactional creation, detached HEAD,
  dirty-worktree protection and force behavior.
- git-checkout(1), Description, branch-related Options, Detached HEAD and
  Argument Disambiguation. Existing explicit path checkout remains the index-and-worktree work's.
- git-reset(1), Description and Options: soft/mixed/hard, ORIG_HEAD and refresh.
- git-reflog(1), Description and Options: HEAD records branch switching; reflog
  management/expiry and revision selectors are not implemented here.

No new gitformat-* or gitprotocol-* parser was introduced. Packed-refs header
traits and peeled lines were measured with the pinned executable alongside the
layout/pack-refs documentation. The inherited object and index format sources
remain authoritative for those parsers.

`tools/refs-measure.py`, `refs-tag-log-measure.py`, `refs-tag-date-measure.py` and
`refs-cleanup-measure.py` retain original black-box experiments. They distinguish
current-branch rename's two HEAD log records, same-OID attached/detached reset,
tag subjects/UTC committer dates, and repeated AUTO_MERGE cleanup attempts.
The first detached matrix accidentally prepared two different index timestamps;
the corrected harness copies one prepared fixture to both tools, without
changing or normalizing expected bytes. The original red captures are retained.

Implementation references are only den's own object/header, commit identity,
index transaction, worktree installation, history abbreviation and walk APIs.
There is no subprocess, Git, external VCS or codec implementation in production.
The signed oracle source was built without opening implementation files.
Building the identical pinned image at `/work/den`, rather than `/work`, was
necessary to reproduce the unchanged oracle binary SHA-256.

## Merge and revert (den#22)

Read only the versioned Git v2.56.0 Documentation pages before implementation:

- git-merge(1), Description, Options, Pre-merge Checks, Fast-forward Merge,
  True Merge, Merging Tag, How Conflicts Are Presented and How to Resolve
  Conflicts. True Merge specifies stages and AUTO_MERGE; Options describes abort.
- merge-options.adoc, commit/no-commit, edit/no-edit, fast-forward controls,
  messages, squash, statistics, strategies and unrelated histories.
- merge-strategies.adoc, ort, recursive virtual ancestor trees, rename handling
  and the histogram default; other strategies remain outside this surface.
- git-merge-base(1), Description, Operation Modes, Options and Discussion:
  all best common ancestors, dominance and criss-cross ambiguity.
- git-revert(1), Description and Options: inverse changes, root/single commits,
  no-edit/no-commit and the mainline requirement for merge commits.
- git-merge-file(1), Description, Options and Examples: marker labels,
  conflict counts, merge/diff3/zdiff3 and its distinct Myers default.
- git-read-tree(1), Merging: 3-way stages, trivial collapse and index safety.
- gitformat-index(5), Index Entry and Resolve Undo: stage flags, sorted paths,
  REUC pathname, three octal modes and optional object IDs.
- gitrepository-layout(5), Description: objects, refs, packed-refs, HEAD and
  configuration. Merge-state file semantics come from git-merge above.

No new gitprotocol-* page or parser was used. The only implementation references
were den's own object/walk, index, worktree, commit, diff and rename boundaries.
The signed oracle source was built without opening implementation files.

Independent black-box fixtures measure commands and all resulting files; the
file client tests generated edit triples, and the base client constructs DAGs
through commit-tree. Early captures exposed nearby-conflict coalescing, literal
full-ref message labels, revert's direct commit path and its retained AUTO_MERGE.
Dirty true merges also create internal recovery objects and transient index
metadata. Those inputs now refuse without mutation and remain named non-parity
captures; no files were excluded or oracle expectations changed to excuse them.
The default tree consumer refuses repeated-base-line and multi-hunk ambiguity
rather than claiming the file API's Myers result is generally ort-compatible.

## Cherry-pick, rebase and sequencer (den#24)

Read the versioned Git v2.56.0 Documentation pages, not implementation files:

- git-cherry-pick(1), Description, Options (authoring, empty commits, redundant
  commits and no-commit), Sequencer Subcommands and Examples.
- git-rebase(1), Description, Transplanting a Topic Branch with --onto, Mode
  Options, Options, Behavioral Differences, Interactive Mode and Rebasing Merges.
  Interactive, apply and real-merge replay remain named refusals.
- git-revert(1), Description, Options and Sequencer Subcommands; sequencer.adoc
  in full for continue, skip, quit and abort semantics.
- gitrepository-layout(5), Description, especially HEAD, refs and logs. This
  page does not specify the sequencer/rebase metadata schema; those bytes were
  measured, not attributed to an absent documentation section.
- git-commit(1), Commit Information, Environment and Configuration Variables,
  and Files: source author versus current committer, editor selection and
  COMMIT_EDITMSG lifetime. Existing identity/date parsers remain shared.
- git-reflog(1), Description and Options, especially HEAD's branch-switch records.

No new gitformat-* or gitprotocol-* parser was introduced. Existing object,
index/REUC, ref and worktree documentation remains authoritative. Implementation
references are den's own walk, mergetree/file, index, refs, commit and diff APIs;
there is no Git, shell, Python or external codec dependency in production.

The independent replay matrix captures every intermediate process's output,
status and complete repository/worktree state. Measurements distinguish direct
and continued cherry-pick messages/reflogs, initially empty versus redundant
commits, progress files, rebase's inert author-script, hard versus merge-style
recovery, and ref failures after index/worktree publication. Rebase backup-help
text is measured command output, not copied implementation source.

The initial generic commit guard still rejected CHERRY_PICK_HEAD; retained reds
led to its measured removal. Further retained discrepancies corrected object
publication before dirty/untracked errors, empty direct-path COMMIT_EDITMSG,
index refresh on early exits, recovery diagnostics and failure cleanup order.
Foreign AUTO_MERGE locks and dirty cherry-pick recovery expose stat values from
an earlier observation than the inherited stat proof permits. They now refuse
before writes rather than excluding the index or inventing a proof.

Default rebase uses an original conservative net-line checksum only to refuse
possible upstream patch equivalence. It is deliberately not a patch-id
implementation: path/order omissions and collisions can refuse extra inputs,
never discard commits. Explicit reapplication is measured separately. Actual
editor-dependent continuation remains named; the resolution-commit-then-continue
workflow is compared exactly. No oracle expectation was rewritten to fit a
byte discrepancy.

## Packed object reading (den#26)

Read the Git v2.56.0 documentation URLs, never implementation sources:

- `Documentation/gitformat-pack.adoc`: Checksums and object IDs; pack header,
  entries and trailer; Object types, Object encoding, Size encoding; Deltified
  representation, copy/insert/reserved instructions and OFS offset encoding;
  version-1 trailer definition and complete version-2 index layout. The rev,
  mtimes, multi-pack-index and cruft descriptions were also read; those formats
  are not implemented by this reader.
- `Documentation/gitformat-index.adoc`: File header, Index entry and Extensions;
  especially the v4 reference to OFS_DELTA offset encoding. This is the worktree
  index document, not the source of the pack `.idx` layout.
- Existing den hash/zlib/object and history/refs/merge/replay APIs, the diff and
  replay notes, MAP/SOURCES and the tracked Wolf language guide. No Git, libgit2 or
  other VCS/codec implementation source was opened.

The pack reader and test encoder are original implementations of the format.
Python zlib/CRC32 and the pinned Git executable are independent test oracles,
not runtime dependencies. Git `gc`, `repack`, `pack-objects`, `index-pack`,
`cat-file`, `verify-pack` and `fsck` generate and inspect the fixtures. Synthetic
small packs exercise large-offset slots without claiming a multi-gigabyte test.
A probe of `index-pack --index-version=2,1` produced a tiny index the same Git
binary rejected as `wrong index v2 file size`; normal interoperability uses
`--index-version=2`, with the nondefault threshold behavior kept separate.

The first packed matrix exposed a harness error: repacking an already-packed
fixture without `--keep-unreachable` dropped its unreferenced commit. The fixture
builder now preserves and compares the entire before/after OID sets; command
expectations were not weakened. A structural offset witness was corrected to
mutate the first physical offset, not the first lexicographic name's offset,
so it isolates the intended first-entry invariant.

## Shared revision grammar (den#28)

Read only Git v2.56.0 documentation, never implementation sources:

- `Documentation/revisions.adoc`, included by gitrevisions(7): Specifying
  Revisions, full/prefix object IDs, documented refname search order and
  pseudorefs; numeric/date/previous-checkout/upstream/push selectors; ordered
  parent/ancestor chains, empty and typed peels, message searches, literal
  tree paths and index expressions. Specifying Ranges: exclusions, two-dot,
  symmetric three-dot, parent-set shorthands and the complete range summary.
- `Documentation/git-rev-parse.adoc`: Description, Options for Output
  (verify, quiet, symbolic and short forms), Options for Objects and Examples.
  The remaining parseopt/quoting documentation was read but not implemented.
- Versioned documentation URLs:
  https://raw.githubusercontent.com/git/git/v2.56.0/Documentation/revisions.adoc
  and https://raw.githubusercontent.com/git/git/v2.56.0/Documentation/git-rev-parse.adoc.
- Den's own object/ref/HEAD/reflog, ordered raw commit parents, walk and diff
  APIs, plus the pack-reading, replay, refs and diff notes. The existing lossless first-paragraph
  subject function moved unchanged from commit/support.lu into object/subject.lu;
  commit.subject remains a compatibility wrapper. Date formatting uses the
  pinned std.time UTC formatting surface, not an external implementation.

`tools/revision-test.py` constructs commits, tags, ref collisions, real short-OID
collisions, literal raw tree names and deterministic reflogs independently.
The pinned binary supplies expected successful and malformed/ambiguous process
results on loose and packed copies; every repository/worktree file remains in
read-only comparisons. Inherited refs/merge/replay harnesses independently
exercise mutation consumers and retain their original state/stat proof.
`hint-measure.py` retains commit/blob and tag/blob measurements: log selects a
unique commit-ish without a warning, while untyped rev-parse/cat-file remain
ambiguous. Hint dates, first-paragraph subjects, tag names and type ordering
are measured output, not rules attributed to prose that does not specify them.

An initial exploratory runner mistakenly selected the image's system Git 2.43
instead of the built oracle. Those provisional captures and identity files are
retained but not counted as Git 2.56 parity. The correct oracle was then built
at the pinned `/work/den` path, its c4848492… binary digest read twice, and the
revision harness now asserts its full pinned SHA256 before measuring anything.
No expectation was changed to fit that mistake. The later type/path diagnostic
and `heads/topic` merge-message counterexamples remain retained reds; correct
production behavior follows the independent pinned observations.

## Wire protocols and atomic logical refs (den#39)

Only published Git documentation and the pinned Git 2.56.0 executable were used:

- `gitprotocol-common(5)` / `Documentation/gitprotocol-common.adoc` at v2.56.0:
  binary pkt-line lengths, the 65,520-byte inclusive maximum, flush versus empty
  data, and the requirement to accept text with or without its optional final LF.
- `gitprotocol-v2(5)` / `Documentation/gitprotocol-v2.adoc` at v2.56.0: transport
  version selection, capability advertisement, command/delimiter/flush requests,
  stateless negotiation rounds, ls-refs/symrefs/peeling/unborn HEAD, fetch wants,
  haves, done, include-tag, packfile sections and sideband. Shallow/filter/URI and
  other unimplemented command features are not advertised by den.
- `gitprotocol-pack(5)` / `Documentation/gitprotocol-pack.adoc` at v2.56.0: file
  service processes, the Git transport's NUL-delimited service request and extra
  version parameter, receive-pack advertisement, old/new/ref commands, deletes,
  raw pack placement and report-status. Receive-pack uses this documented framing,
  not an invented protocol-v2 push command.
- `gitprotocol-capabilities(5)`, published receive capabilities: report-status,
  delete-refs, ofs-delta, quiet and atomic. Atomic is specified as an all-or-none
  ref-update outcome; this is not a statement about crash durability or isolation
  for arbitrary concurrent readers.
- `gitformat-pack(5)` / `Documentation/gitformat-pack.adoc` at v2.56.0: pack-v2
  headers, type/size varints, whole/OFS/REF entries, delta instructions, the pack
  checksum and external REF bases in thin packs. Existing packed-ref format and
  repository-layout documentation from the refs work supplies the publication
  format; no Git ref-transaction implementation was read.

The exact versioned documentation URLs have the form
`https://raw.githubusercontent.com/git/git/v2.56.0/Documentation/<page>.adoc`.
The rendered manuals are at `https://git-scm.com/docs/gitprotocol-common`,
`gitprotocol-v2`, `gitprotocol-pack`, `gitprotocol-capabilities` and
`gitformat-pack` on the same documentation site. No implementation source,
sample hook/template content, libgit2 or another VCS implementation was read.

`tools/wire-test.py` independently constructs fixed-identity fixture repositories,
starts the real pinned file services and daemon, and checks both directions.
Native independently compiled den services replace shell wrappers, and self-hosted
file clone/atomic push also run with empty PATH/GIT_EXEC_PATH. Raw captures retain
argv, selected environment changes, stdin, stdout, stderr, exits and daemon
teardown. Quiet success bytes are compared separately from refs, canonical objects,
index entries, worktree bytes and fsck. General failure-text/porcelain parity is
not inferred from successful transport operations.

`tools/wire-pack-test.py` obtains complete none/OFS/REF and real external-base thin
streams from the pinned pack-objects executable. Its independent Python framing
inspection proves that the intended delta entry kinds/bases actually occur;
Git index-pack and canonical cat-file bodies validate the independent importing
client. Missing bases, checksum/framing/size/delta failures and strict trailing
input are retained with immutable den-store snapshots. Git's index-pack stdin
interface may retain trailing transport data for its caller; that outcome is
recorded, not relabelled as identical refusal behavior.

The packed-ref commit strategy is an original den design: reserve all targets and
packed-refs, publish equivalent old target values before removing loose shadows,
then rename the prepared new packed-ref snapshot once. Explicit failure arguments
exercise every precommit stage through an independent package client. This is not
an assertion about Git's filesystem implementation, a reflog transaction, crash
lock recovery or concurrent reader snapshot isolation. Atomic capability is
withdrawn for the named unimplemented reflog policy.

The review also consulted `git-push(1)` at
`https://git-scm.com/docs/git-push`, specifically the update rules for
refs/heads, refs/tags and other namespaces. Other-namespace commits/tags require
fast-forward/typed-peeling policy; tree/blob updates require force. The original wire client (den#39) conservatively refused changed, non-forced
other-namespace values. The configured-porcelain typed matrix (den#47) replaces that boundary with measured
peeling/fast-forward policy. Distinct and nested tags of the same commit are
accepted outside heads/tags; changed tree/blob values need force. Heads always
require raw commits, including force. The 770 groups cover client and receiver
roles against the pinned executable, comparing acceptance and refs, not exact
failure text/status. Raw process results remain retained. Remote refs/stash
updates retain the measured funny-refname rejection; local stash is unchanged.


## Configured wire porcelain references (den#47)

Published manuals consulted at `https://git-scm.com/docs/`, with local HTML/text
copies retained in the lane's documentation inputs:

- `git-remote(1)`: Commands (add, rename, remove, set-url, get-url), Discussion,
  Exit Status and Examples; scalar URL and tracking-ref/config effects.
- `git-config(1)`: Syntax; remote URL/pushurl/fetch/push/uploadpack/receivepack,
  branch remote/merge/rebase, remote.pushDefault, push.default, pull.rebase,
  pull.ff and advice configuration. Raw config editing is an original den design,
  not an assertion about Git's file-update implementation.
- `git-fetch(1)`: Options (--prune, --upload-pack), configured remotes/refspecs,
  Output, Configured Remote-tracking Branches and Pruning.
- `git-push(1)`: namespace/type rules, --set-upstream, --force-with-lease,
  --receive-pack, configured defaults, Output and Examples. No-op and explicit
  force/plus interactions with leases were separately measured black-box.
- `git-pull(1)`: Description, Options (--rebase, --no-rebase, --ff-only, --ff,
  --no-ff), configured branch/upstream defaults and divergent-policy behavior.
  Pull reuses den's existing measured merge/replay boundaries.
- `gitprotocol-v2(5)`: protocol capability advertisement and ls-refs/fetch;
  the already listed `gitprotocol-pack(5)` SSH/extra-parameter transport rules
  and `gitprotocol-common(5)` reserved ERR framing remain the wire references.

The SSH fixtures select owned wrapper executables exporting protocol v2 because
the interop host's ordinary sshd does not accept GIT_PROTOCOL. No sshd/key configuration
was changed and no protocol-v0 fallback was implemented. Full raw results,
canonical object checks and exact-input-bound service stderr review remain
separate from logical typed-policy parity. No VCS implementation source was read.

## Smart HTTP transport references (den#65)

Git 2.56.0 documentation, read as published text:

- `gitprotocol-http(5)`: URL Format, Authentication, Session State, General
  Request Processing, Smart Clients (the `info/refs?service=` discovery, the
  first-pkt-line check, the `# service=` banner and its flush), Smart Service
  git-upload-pack and Smart Service git-receive-pack.
- `gitprotocol-v2(5)`: HTTP transport (the `Git-Protocol: version=2` header,
  stateless requests), capability advertisement, `ls-refs`, `fetch`, and the
  response-end packet.
- `gitprotocol-common(5)`: pkt-line, the optional LF, and flush, delimiter and
  response-end packets.
- `gitprotocol-pack(5)`: push requests, report-status and side-band-64k.
- `git-clone(1)`, `git-fetch(1)`, `git-push(1)`: description and transport
  options; `git-http-backend(1)`: services, `http.receivepack` and the CGI
  environment; `git-config(1)`: `http.*`, `credential.helper` and `remote.*.url`.

Specifications:

- RFC 9110: origins, userinfo, redirection, authentication challenges, status
  codes and content types.
- RFC 9112: message, request and status-line framing, field syntax and obs-fold,
  Content-Length precedence, chunked transfer coding with extensions and trailers,
  incomplete messages and persistence.
- RFC 7617: the Basic scheme, user-pass encoding and control-character refusal.
- RFC 3986: authority, path, query, fragment, percent-encoding and relative
  references.
- RFC 7468: the PEM certificate form, decoded by the live rows' harness to the
  DER bundle den reads.
- RFC 5280: UTCTime through 2049, used for the not-yet-valid fixture.

Organisation-owned code read: wolf-std `d4a4d4c` (`std/x/tls/client`,
`std/x/tls/cert`, `std/net`, `std/fs`, and its public-PKI note), and wolf's
memory-region note for `[mem.region.outer-write]`.

Black boxes: the pinned Git 2.56.0 and its `git-http-backend`, and OpenSSL
3.0.13 (`s_server`, `req`, `x509`, `ca`) from the oracle container, each
checked by digest before use. github.com is reached only by the live rows.
No Git, libcurl, HTTP-library or TLS-library implementation source was read.

## Streamed packs and the live rows' argv (den#67)

Git 2.56.0 documentation, read as published text:

- `gitformat-pack(5)`: pack and idx version 2 (header, object entries, the
  size and type encoding, OFS_DELTA offsets and REF_DELTA names, the
  deltified representation, the trailer, the fan-out, CRC-32 and 64-bit
  offset tables, the idx checksum).
- `git-index-pack(1)`: what indexing a received pack produces, `--fix-thin`
  (why den asks for no thin pack instead) and `--max-input-size`.
- `gitprotocol-v2(5)`: `fetch` arguments (`thin-pack`, `ofs-delta`,
  `no-progress`, `done`) and the packfile section's side-band bands.
- `gitprotocol-pack(5)` and `gitprotocol-http(5)`: the pack transfer and the
  smart RPC response a fetch streams through.
- `git-clone(1)`, `git-fetch(1)`; `git-config(1)`: `core.bigFileThreshold`
  (den's per-object cap), `core.deltaBaseCacheLimit` (the resolution
  path's bound), `fetch.unpackLimit` and `transfer.unpackLimit` (a small fetch
  goes loose), `maintenance.autoDetach` (den#66), `remote.<name>.url`, and
  `GIT_CONFIG_COUNT`.
- `gitremote-helpers(7)`: a remote helper is started with the remote's name
  and its URL as arguments, which is why the live push row reads the server's
  advertisement itself rather than through Git.
- `git-maintenance(1)`: automatic maintenance after a command, and its
  detached form.

Black boxes: the pinned Git 2.56.0 (clone, fetch, daemon, http-backend,
repack, verify-pack, fsck, and `GIT_TRACE`/`GIT_TRACE2_EVENT` for its
children's argv), a field Git 2.56.0 from Homebrew, and the pinned OpenSSL
3.0.13 (`s_server` for the fixture, `s_client` for the live advertisement).
Organisation-owned: the wolf book's chapters on lists (a list slice is a copy)
and regions, and wolf-std's `fs` (`read_at`, `read_into`). No Git, libgit2,
JGit or other implementation source was read.

## Everyday wire gaps (den#74)

Git 2.56.0 documentation, read as published text:

- `git-push(1)`: `<refspec>`, how a destination outside `refs/` is placed
  against the remote's refs or from the source's namespace, the refusal when
  neither works, `-u`; `git-config(1)`: `advice.pushUnqualifiedRefname`,
  `push.default`, `lsrefs.unborn`, `remote.<name>.fetch`.
- `git-clone(1)`: `<directory>` and its "humanish" default, `--bare`, an
  existing empty destination.
- `git-ls-remote(1)`: every option, `<patterns>` matched against a ref's tail,
  the output format, `--exit-code`; `gitglossary(7)`: glob.
- `git-rev-parse(1)`: `--verify`, `-q`, `--abbrev-ref`, `--symbolic-full-name`,
  `--short`, `--show-toplevel`, `--git-dir`, `--absolute-git-dir`,
  `--is-inside-work-tree`, `--is-inside-git-dir`, `--is-bare-repository`,
  `--show-prefix`, `--show-cdup`; `gitrevisions(7)`: the `<refname>` order and
  `<branchname>@{upstream}`; `git(1)`: `GIT_CEILING_DIRECTORIES`.
- `git-fetch(1)`: `<refspec>` (globs, negative refspecs, `tag <tag>`, no
  destination), the configured remote-tracking branches and the opportunistic
  update, FETCH_HEAD, the output format and exit status.
- `gitprotocol-v2(5)`: `ls-refs` (`symrefs`, `peel`, `ref-prefix`, `unborn`).

Black boxes: the pinned Git 2.56.0 (push, clone, ls-remote, rev-parse, fetch,
daemon, http-backend, fast-import, repack) and a field Git 2.56.0 from Homebrew.
The humanish rule, the placement of a short push destination, the fetch
report's unpadded form after a rejection and which tags a fetch follows were
measured black-box and are described in the note in den's own words.
Organisation-owned: burrow's `tools/measure-den` fixture generator (den#63's
fixture, by value), the wolf book's chapters on lists and regions, wolf-std's
`list` (`reserve`). No Git, libgit2, JGit or other implementation source was
read.

The checkout's reader and syncs (den#63, after the first change):
`git-config(1)`'s `core.fsync` (its components and the default on most
platforms, `committed,-loose-object`) and `core.fsyncMethod`, read as
published text. The sync modes (`src/fsync/fsync.lu`) read the same entry, and
its `core.fsyncObjectFiles` and `GIT_CONFIG_COUNT` text, again as published
text; no implementation source was read. Black boxes: the pinned Git's clone of a public organisation
repository (pelt) under strace (a system call census, and each sync call with
its path and time) and under a preloaded library counting its sync calls
(`tools/sync-census.c`, own code); macOS `sample` profiles of den's own
clone. No implementation source was read.

The bounds at scale (den#73): `gitformat-pack(5)` (entry headers, OFS and REF
deltas, the trailer), `gitprotocol-v2(5)` (`fetch`: `include-tag`,
`ofs-delta`, the `packfile` section and its side band), `gitprotocol-pack(5)`
(receive-pack's pack after the commands), `git-config(1)`'s
`receive.unpackLimit` and `transfer.unpackLimit` (a push of 100 objects or
more is kept as a pack) and `core.deltaBaseCacheLimit` (a cache of bases
rebuilt along delta chains, the idea den's reader cache follows), RFC 1951
(the Huffman construction, rewritten as two queues with the same lengths) and
RFC 1950. Fixtures: 50,000 objects written by the pinned Git's fast-import
from own generators, and i3's public history (https://github.com/i3/i3, a
bundle of `next` at `8a97b0f`, 41,341 objects, pinned by its sha256), cloned
offline from the bundle, or, where none is staged, that commit fetched from
the public repository without tags, its objects held to one content digest.
Black boxes: the pinned Git and the field Git as
clients and servers of every row, `git fsck`, `cat-file --batch-check` and
`rev-list --objects`; macOS `sample` profiles of den's own processes. No
implementation source was read.

## Submodules (den#77)

Git 2.56.0 documentation, read as published text:

- `gitsubmodules(7)`: the layout, active submodules (`submodule.active`,
  `submodule.<name>.active`, a URL as the fallback), the forms a submodule
  takes, and the security notes on names.
- `git-submodule(1)`: `status`, `init`, `update` (checkout, `none` and the
  modes left as refusals), `sync`, `foreach` and its variables, and the
  commands left as refusals.
- `gitmodules(5)`: every `submodule.<name>.*` key and the relative URL rule.
- `gitrepository-layout(5)`: `modules/`.
- `git-config(1)`: `submodule.*`, `submodule.recurse`,
  `extensions.submodulePathConfig`, `url.<base>.insteadOf`,
  `url.<base>.pushInsteadOf`, `protocol.allow`, `protocol.<name>.allow`,
  `fetch.recurseSubmodules`, `push.recurseSubmodules`, `diff.submodule`,
  `diff.ignoreSubmodules`, `status.submoduleSummary`; `GIT_PROTOCOL_FROM_USER`
  in `git(1)`.
- `git-clone(1)`, `git-status(1)`, `git-diff(1)`, `git-fetch(1)`,
  `git-pull(1)`, `git-checkout(1)`, `git-switch(1)`, `git-reset(1)`,
  `git-rm(1)`, `git-add(1)`, `git-commit(1)`, `git-push(1)`, `git-ls-tree(1)`
  and `git-ls-files(1)`, for their submodule options.

Black boxes: the pinned Git 2.56.0 (two probes, 501 steps, kept in the
history at commit 3281f37, and every row) and a field Git
2.56.0 from Homebrew for development rows. The census read public repository
metadata through the GitHub API; only aggregates are kept. No Git, libgit2,
JGit or other implementation source was read.

## Identities as Git reads them (den#75)

Git 2.56.0 documentation, read from the release tarball (Documentation/
only, digest checked against `den-oracle.toml`):

- `git-fsck(1)`: `--strict`, FSCK MESSAGES, and `fsck-msgids`: the
  author/committer ids (`badDate`, `badDateOverflow`, `badEmail`, `badName`,
  `badTimezone`, `missingEmail`, `missingNameBeforeEmail`,
  `missingSpaceBeforeDate`, `missingSpaceBeforeEmail`, `zeroPaddedDate`) and
  their default severities.
- `git-config(1)`: `fsck.<msg-id>`, `fsck.skipList`, `fetch.fsckObjects`,
  `receive.fsckObjects`, `transfer.fsckObjects` (each defaults to false; fetch
  and receive fall back to transfer), `user.name`, `user.email`,
  `author.*`, `committer.*`.
- `git-commit(1)`, COMMIT INFORMATION (`<`, `>` and LF stripped);
  `git-commit-tree(1)`; `git-var(1)` (`GIT_AUTHOR_IDENT`).
- `pretty-formats` (the placeholders `%H %h %T %t %P %p %s %b %B %n %%` and
  the author and committer ones; `format:` and `tformat:`);
  `rev-list-options` (`--date`).

Black box: the pinned Git 2.56.0 over the shapes in `tools/identity-test.py`
(fsck plain and `--strict`, clone and push with and without the fsckObjects
settings, cat-file, log, show, the placeholders, blame, amend, cherry-pick,
rebase, commit, commit-tree and tag), and a field Git 2.56.0 from Homebrew.
The checks, the readers' split and the date rules are inferred from those
runs and written in den's own words (the measured base is kept in the history
at commit 3281f37).
No Git, libgit2, JGit or other implementation source was read.

## Local time zones (den#84)

Git 2.56.0 documentation, read from the release tarball (Documentation/
only, digest checked against `den-oracle.toml`): `date-formats.adoc` (the
date forms and their zones), `git-commit(1)` (`--date`, COMMIT
INFORMATION), `git-var(1)` (`GIT_AUTHOR_IDENT`, `GIT_COMMITTER_IDENT`).
POSIX's description of the TZ variable, and RFC 8536 for the zone files'
layout, as wolf-std's `std.time` already cites them.

Black box: the pinned Git 2.56.0 in the oracle image (Ubuntu 24.04, its C
library 2.39) over the values and dates in `tools/zone-test.py`, through
`git var` and `git commit`; to place a change's exact instant, the same C
library's `localtime` in that image, each such reading then confirmed
through Git. The lenient readings, the wall-clock correction and the epoch
threshold are inferred from those runs and written in den's own words
(with den#84; the note is kept in the history at commit 3281f37). No Git, C library, tzcode or other
implementation source was read.

## A remote that stops sending (den#118)

Git 2.56.0 documentation, read from the release tarball (Documentation/
only, its digest checked against `den-oracle.toml`): `config/uploadpack.adoc`
(`uploadpack.keepAlive`: an empty keepalive packet every 5 seconds by
default while the pack is prepared), `gitprotocol-v2.adoc` (the packfile
section's side-band, and `0005\2` as a keepalive under `sideband-all`),
`config/http.adoc` (`http.lowSpeedLimit` and `http.lowSpeedTime`, off by
default).

Black box: the pinned Git 2.56.0 and den against a local remote, the
pinned `git-http-backend` behind the smart-HTTP gateway of
`tools/http-git-test.py` (plain, and TLS through the pinned OpenSSL), that
stops sending mid-pack: silent, keepalive packets only, or progress packets
only. Git waited in every case until it was stopped. The stall server follows
the http-live-stall rows of the gate-hardening work, given the gateway's TLS
mode. No Git, libgit2, JGit or other implementation source was read.

## Publication order

No new reference was read. The order den follows (an object's bytes, its
directory, then `objects/`, before any record names it) restates the loose
writer's existing order. `tools/publish-order.c`, a preloaded log of each sync,
each open with write intent, each rename, link and removal and each write to
standard output, is own code in the shape of `tools/sync-census.c`; the rows of
`tools/durable-order-test.py` build their fixtures with the Git on PATH, a black
box. No Git or other implementation source was read.
