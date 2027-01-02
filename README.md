# den

A version control system in [wolf](https://github.com/wolffe-lang/wolf-lang),
working toward Git-compatible repositories and wire protocols. Where a wolf
keeps what it has.

**State: loose and packed objects, index/worktree commands, bounded local history operations, and experimental file/git/SSH wire services.**
This is not a replacement for Git; M2, M3, M4 and M5 remain incomplete. Log/show support
bounded loose or packed history; branches, tags, branch switching and resets share
loose/packed ref storage. Merge, single-commit revert, cherry-pick and linear
rebase cover the measured subsets below. Full replay
semantics, gc policy and wider transport policies remain unfinished. Text diff has
two recorded equal-cost alignment differences; binary patches reconstruct the
exact blobs but do not always use Git's byte representation. `den --version`
prints version `0.1.0` and compiler provenance. Release builds record the actual
pinned compiler; an ordinary local source build reports an unrecorded compiler.
See [MAP](docs/MAP.md) for API contracts and [FORMATS](docs/FORMATS.md) for
measured bytes and documentation discrepancies.

## Install 0.1.0

Release preparation targets macOS arm64 (`aarch64-apple-darwin`) and Linux
x86-64 (`x86_64-unknown-linux-gnu`). A release workflow creates a **draft**;
these instructions apply only once `v0.1.0` has been published on the
[release page](https://github.com/wolffe-lang/den/releases).
Other platforms have no prebuilt archive in this release.

Download `den-0.1.0-TARGET.tar.gz` and its `.sha256` sidecar into an empty
directory, replacing `TARGET` with your platform above. Before unpacking, run:

```sh
# Linux:
sha256sum -c den-0.1.0-TARGET.tar.gz.sha256
# macOS:
shasum -a 256 -c den-0.1.0-TARGET.tar.gz.sha256
tar -xzf den-0.1.0-TARGET.tar.gz
cd den-0.1.0-TARGET
./den --version
```

The archive contains the executables, license, documentation, toolchain pins
and `BUILD.json` provenance. Keep it outside system directories and add its
absolute directory to your PATH if desired. Checksums detect altered bytes;
they do not replace a trusted download channel or constitute signed releases.
Homebrew and AUR recipes are prepared separately after published hashes are
known; preparation does not imply that either package is already available.


## Machines and pins

| Role | Machine / identity |
|---|---|
| Behavioral oracle | Git 2.56.0, signed kernel.org tarball; default build, Ubuntu 24.04 image pinned by digest |
| Development witnesses | Two Linux x86-64 development hosts: one's core blocks for local object/history work; the other's CPUs 4–7 for wire protocols and 12–15 for the initial census; rootless containers under core locks |
| CI PR gate | ubuntu-24.04, pinned container and oracle, including planner tests |
| CI full field leg | macOS arm64 with Homebrew Git; nonblocking observation, not the oracle |
| Toolchain | wolf 0.2.44 ee205c20, lupin 0.1.63 tag 2becebc4 (binary embeds 5f1f1c9), pinned std 20e8daba (the std the wolf archives bundle) |
| Newest wolf release | wolf 0.2.44, the pin itself, with the std it bundles: den must build with it too (`tools/check-newest-wolf`) |

Archive and oracle pins are in `wolf-toolchain.toml` and `den-oracle.toml`.
Downloads fail on a digest mismatch. The 0.2.44 release reads (two) and its tag
object, which `tools/check-newest-wolf` holds the pin to, are in
`notes/pins-0.2.44/`. The other pin evidence (each pinned archive's hash, lupin
0.1.63's reads and tag, earlier pins' reads with archive/staged-runtime and
complete std comparisons for Linux and Mac, the original signature verification
and the matching oracle builds) left the tree after commit 3281f37 and stays in its history.

## Commands implemented so far

| Area | Commands and supported surface |
|---|---|
| Objects | `init`, `hash-object`, `cat-file -p/-t/-s`, `mktree`, `commit-tree`, `mktag` |
| Wire | `clone [-q] [--bare] URL [DIRECTORY]`; explicit `fetch -q URL SRC:DST`; configured/default `fetch [--prune]`, `fetch [-q] [-f] REMOTE REFSPEC...`, `pull` merge/rebase and `push`, `push -u`, short push destinations placed as Git places them, plain/explicit `--force-with-lease`, `--force` and `--atomic`; `ls-remote` with `--heads`/`--branches`, `--tags`, `--refs`, `--symref`, `--exit-code` and patterns; `upload-pack`, bare `receive-pack`, and one-session loopback `daemon` within the limits below |
| Packs | `pack-objects` from stdin object IDs to `objects/pack/pack`, OFS/REF deltas or no deltas; `verify-pack [-v]`; `count-objects [-v]`; bounded `fsck --full`, with Git's author/committer diagnostics; `repack -a -n [-q] [-d] [-k]` and `prune-packed [-n] [-q]` within the limits below |
| Index | `write-tree` over nested index v2/v3/v4 entries; exclusive `index.lock` writes, stat fields, flags and TREE cache updates |
| Config / ignore | `config --get`, set/`--add`/`--unset`/`--unset-all`/`--replace-all` with local/global/file destinations; bounded `remote add/remove/rename/-v/get-url/set-url` and `branch --set-upstream-to`; `check-ignore` with provenance, negation, tracked-file bypass and `--no-index` |
| Worktree | `add` paths/directories, `-A`, `-u`, `--ignore-removal`, `-f`, `-N`, `--chmod`; `rm`, `mv` and their implemented safety/force/recursive options |
| Status | Human, short and porcelain v1, branch/unborn/detached headings, NUL output, untracked grouping and ignored paths |
| Commit | Ordered `-m`, `-F`, `-a`, `--amend`, `--reset-author`, `--author`, fixed `--date`, cleanup modes, quiet and allow-empty options; attached/detached HEAD and loose-over-packed branch updates |
| Diff | Worktree/index, `--cached`, two commits/trees or blobs; unified context, final-newline markers, modes, binary patches, stat/name forms, rename/copy detection and common pathspec magic |
| History | `log` default/oneline/short/full/fuller, user formats (`--format=`, `format:`, `tformat:`) over `%H %h %T %t %P %p %s %b %B %n %%` and the author and committer placeholders, `-n`, `--skip`, `--reverse`, `--first-parent`, fixed date formats, patch/stat, short/full/no/terminal-auto decorations; `show` commits, trees, blobs, annotated tags and `REV:path`; default-format display of `refs/notes/commits` notes; every identity line read as Git reads it |
| Restore | Index-to-worktree `restore`, `--staged`, `--worktree`, `--source`; `checkout [<tree-ish>] -- <paths>` |
| Refs | Loose and packed refs with peeled tag records; branch list/create/force/delete/rename, lightweight and message-supplied annotated tags, command reflogs |
| Branch worktree | `switch` and branch `checkout`, `-c`/`-b` creation, explicit and implicit detached HEAD, dirty-worktree protection; `reset --soft/--mixed/--hard` |
| Merge | Fast-forward, already-up-to-date, bounded regular-file three-way merges, conflict stages and merge/diff3/zdiff3 markers; `--no-ff`, `--ff-only`, `--squash`, `--no-commit`, `--no-edit`, `-m`, `-F`, `--abort` |
| Revert / resolution | Single ordinary or root commit, `--no-edit`, `--no-commit`; merge-parent refusal; `add` saves REUC when resolving/deleting higher stages, and `commit` completes a resolved merge |
| Cherry-pick | Single commits and explicit commit lists; preserved source author/date, current committer, durable todo/head/options, conflicts, resolved `--continue`, `--skip`, `--abort`, `--allow-empty`, `--keep-redundant-commits` and `--empty=keep/drop/stop` |
| Revisions | Shared bounded parser/evaluator: documented ref precedence, full/prefix OIDs, pseudorefs, parent/ancestor chains, object peels, literal `REV:path`, numeric reflogs, previous checkout and `B@{upstream}`; `log` exclusions/ranges and `diff` dotted endpoints; `rev-parse` revisions, `--verify`, `-q`, `--abbrev-ref`, `--symbolic-full-name`, `--short`, `--show-toplevel`, `--git-dir`, `--absolute-git-dir`, `--is-inside-work-tree`, `--is-inside-git-dir`, `--is-bare-repository`, `--show-prefix` and `--show-cdup` |
| Blame | Default columns, numeric/offset `-L` unions, `-w`, ordered merge parents and `--first-parent`, whole-file renames, raw line bytes, `--porcelain` and `--line-porcelain`; conservative alignment limits below |
| Stash | `push`/bare/`save` with `-m`, `-q`, `--keep-index`; `list`; `show` (diffstat default, any diff option); `apply`/`pop` over the shared merge plan against the index tree; `drop` (reflog record rewrite) and `clear`; `stash@{N}` and bare `N` through the shared evaluator |
| Notes | `notes add` (`-m`, `-f`, `--allow-empty`), `show`, `list`, `remove` (`--ignore-missing`) and `get-ref` over `refs/notes/commits`; any permitted fan-out read, the measured fan-out written |
| Submodules | `clone --recurse-submodules[=<pathspec>]`; `submodule add [-b BRANCH] [--name NAME] [-f] [--] URL [PATH]`, `status`, `init`, `update [--init] [--recursive]`, `sync`, `foreach`; gitlinks in `ls-tree`, `ls-files`, `cat-file`, `log`, `show`, `diff` (`--submodule=short|log|diff`, `--ignore-submodules`) and `status`; `add`, `commit -a`, `reset`, `checkout`, `switch` and `rm` of gitlinks; within the limits below |
| Rebase | Linear current-branch replay with explicit upstream, `--onto`, `--reapply-cherry-picks`, durable `rebase-merge` state, conflict stops, skip/abort and continuation after an explicit resolution commit; editor-dependent continuation remains refused |

Status, commit summaries and diff share one rename/copy pairer. Exact OIDs are
matched first; edited regular files use measured chunk-hash similarity, with
50 percent as the default threshold. Executable-bit changes do not prevent
regular-file pairing. A 100-percent score can result from fingerprint
collisions and is not an identity test; summaries still count actual edits.
Quiet commit remains independent of display scoring.
For an ordinary staged `commit -q -m` with a parent, den compares the old
directories with the trees it builds from the index. It reads the old root
and descends only into directories whose tree changed. A missing or corrupt
old tree on the changed path stops the commit; one in an unchanged sibling
does not. A commit with nothing staged still reports status.

An ordinary commit checks tracked files like Git's status. If their stat
fields match the index, den reads only those whose mtime is in the index
file's own second or later. If it cannot get the index time it reads them
all. This deliberately shares Git's blind spot: an in-place edit of the
same size with the old mtime restored before the index, and ctime still
in the same second, can go unseen until stat data changes. A racy edit
found while committing another file remains visible to the next status
(`tools/commit-stat-test.py`).

Two text alignment witnesses remain byte-different from Git's default, despite
reconstructing the same files. Each input, context width and both outputs are
bound in `tests/review/diff-hunks.json`; they are not counted as parity.
Binary output is independently decoded and applied in both directions with Git.
The expanded binary corpus has 154 exact bodies and 96 capture-bound encoding
differences out of 250; the strict byte report remains visibly red. Ordinary
headers, literal sizes, blob identities and framing remain exact or validated.

## Build and measure

Run `tools/gate` inside the pinned Ubuntu container, holding the assigned
core-block lock and applying `taskset` inside the container. Rootless hosts
without delegated cpusets must not rely on pinning only the outer process.
Keep the CI build mount `/work/den`: the default oracle binary's pinned digest
also depends on its build path, not merely the base image and version.
The gate checks formatting and that every package manifest lists the den modules
its files use (`tools/module-deps.py`), builds native/release binaries, builds them
again with the newest wolf release and the std it bundles (`tools/check-newest-wolf`;
a release that refuses the tree fails the gate by name), runs actual checked
programs, constructs the corpus twice, compares against the pinned oracle and
builds the static Linux archive. The newest-wolf leaf first reads the pins against
each other (`tools/toolchain-pins-test.py`): the newest release is never older than
the pin, and a next-wolf candidate (`candidate-wolf.toml`, built by a leaf of its
own until wolf releases it) must stay ahead of the pin. The last candidate, the
release workflow's build of 1add9bb (`wolf 0.2.40+dev.1add9bb`), is in 0.2.41, so
its leaf and pin file are retired, and the newest-wolf leaf builds what it built:
den and the five index-check programs on both tiers, and every test program under
`src/` (each `*_test.lu`, nested ones too) on native. The programs built on both
tiers must agree on their E1010 count, since that agreement is why the test
programs build on native alone. `tools/mkden OUTDIR` checks ET_EXEC/no PT_INTERP
and prints full/stripped binary digests. No host-specific glibc is substituted.

GitHub runs three required Linux checks, each in its own checkout:

- `linux x86-64 (integration)` runs progress, wire (including porcelain), HTTP,
  housekeeping and submodule tests. It uploads `integration-evidence`.
- `linux x86-64 (every gate)` keeps its existing name and runs the remaining
  runtime tests, including pack, worktree and merge. It uploads `linux-evidence`.
- `linux x86-64 (distribution)` checks the newest compiler and builds the
  static executable twice from scratch. `distribution-evidence` contains
  the build logs and static checksum.

Both runtime jobs build native and release executables and check their own
upload paths. The recorder prints each command's exit status and elapsed
seconds. To dispatch all three Linux jobs, select `linux integration distribution`.
Local `tools/gate` and `tools/gate-record` without arguments still run the
complete gate in the original order.

### Measurement floor child

The add, pull, diff, transport-helper and speed measurements resolve the native
`true` executable through `PATH` with `tools/measurement-command.py`, rather
than assuming `/bin/true` exists. The selected path is made absolute before a
child changes directory. A missing or non-executable `true` refuses with
`measurement-true-unavailable`, before a failed exec can be counted as a floor.
`tools/check-diff` runs the resolver rows and process-measurement regressions on
both supported host systems. Oracle identities and measurement bounds do not
change.

### Operation progress

Clone, fetch, pull, push, branch checkout/switch/reset, status, log and repack
have command-scoped `--progress` and `--no-progress` switches. Automatic progress
uses stderr only when stderr is a terminal; stdout remains the command's
ordinary byte stream. `--progress` also works with redirected stderr, using
ASCII newline records. `--no-progress` disables the indicator. The last of
those two switches wins, but `-q`/`--quiet` always overrides both. Quiet status
and log suppress the indicator, not their normal stdout.

UTF-8 terminals use a compact single-line indicator, with ASCII fallback for
other locales and dumb terminals. Updates are capped at ten per second across
an operation. Transfers show their initial phase at once; other operations wait
250 ms unless forced. Counts and bytes come from work already performed, with
no percentage when the total is unknown. The indicator is cleared at completion,
without another summary line. It changes neither terminal modes nor cursor
visibility, and never displays repository paths or remote text in its row.

`add`, `commit -a`, and explicit `stash push` also show `Writing objects` on
terminal stderr when object writes take at least 250 ms. They count completed
object-write calls, not newly created files, and show no total. The line ends
with the writes, before stash publishes or resets the worktree. These commands
keep their existing options and quiet behavior; they do not add progress
switches. With `TERM=dumb` they use plain lines. An abrupt signal exit can
leave the last transient frame visible.

For example:

```sh
den clone --progress /path/to/source destination
den fetch --no-progress origin
den status --quiet --porcelain=v1 -z
```

These switches do not implement unsupported operations or lift repository
bounds. In particular, gc remains unsupported. Existing warnings, errors and HTTP remote diagnostics keep
their current behavior. `tools/check-progress --native` exercises policy and
clock units, actual checked results, byte/exit parity and real terminal rows;
without `--native` it exercises native and release tiers. Every step runs even
after one fails; the last line counts and names those that did.

### Speed rows

`tools/check-status-speed` holds four everyday commands to a multiple of the
pinned Git's CPU time on one generated repository (454 tracked files, 42
untracked, a 19 MB pack, a 187 MB work tree): `status --porcelain`,
`diff --quiet`, `diff --cached --quiet`, and a `pull --ff-only` of one commit
over `file://`. Each is measured with a cold index (copied stat words, so every
tracked file is read) and a warm one (refreshed), for the native and the
release build: sixteen rows. A row takes the child's user plus system CPU,
summed over repeated runs to a floor, in samples interleaved between the two
tools, and compares the least of each (the median of the per-sample ratios is
printed beside it). Most rows take five samples of 0.2 s. The four rows whose
Git side takes about a millisecond of CPU or less (warm `status`, warm
`diff --quiet`, and `diff --cached --quiet` cold and warm, named in the table)
take nine samples of 1 s: at five of 0.2 s they moved by up to 22% between
takes. A row passes when the ratio times a 1.10 guardband is at most the row's
ceiling in `tools/speed-bounds.json` and every run's exit status, output and
end state equal Git's. Every timed run, Git's and den's, has optional locks
off (`GIT_OPTIONAL_LOCKS=0`, set by `tools/speed-measure.py` and on each of
`tools/status-measure.py`'s timed runs): neither tool takes the index lock or
writes a refreshed index while timed, so a row times the same read-only work
in both, from the restored cold or warm index. Whether `status` writes a
refreshed index with optional locks on is held separately, by
`tools/status-refresh-test.py`; `tools/status-measure.py` records each tool's
two untimed runs with optional locks on and off. The same run states each
command's peak resident set beside Git's; peaks are not gated here. The leaf counts a row only when its
line and its script's report agree, so a script that stops after printing its
lines fails the leaf by name.

den is near Git at a few hundred files, not at ten thousand. The speed rows
hold at 454 files; at 12,000 files the release build still exceeds the
near-Git target on several commands (den#193). The same leaf measures
eleven ratio rows (`tools/ratio-scale-test.py`): `status` with a cold and a warm
index, `diff` and `diff --quiet` with a warm index and with one file changed,
a fast-forward and a merging `pull`, `stash`, `commit` and `write-tree`, on
one repository generated with fast-import. Status and diff run in place,
never on copies, each state witnessed before it is read. Both tools are
measured through the minimal parent, the least of nine takes for status
and diff and of three for the other commands, in rounds across the rows.
Each ratio is den's figure over Git's for the
same row in the first record, with Git's CPU scaled by how fast the host runs
Git's three longest commands in the take: Git's own short commands move 5 to 10%
between takes, too much to ratchet against. The same-take ratio is printed
beside it, and a Git reading far from its first record fails the row. A metric
passes at or under `NEAR_GIT` times Git's (2.0, for CPU and peak), or inside a
band above it, which its line names. Each metric has its own tolerance: 10% for
CPU, 5% for peak, since den's peaks move under 1% from take to take. The band
reaches the target times that tolerance (2.2 for CPU, 2.1 for peak). A metric
over its band is listed in the tool as a known excess with the ratio it first
read: it prints `KNOWN-OVER`, and fails if its ratio grows past the listed one
by more than its tolerance, or reads at or under the target over its tolerance
(1.82 for CPU, 1.90 for peak) while still listed. The band is there because status's warm CPU reads 1.9 to 2.0 times
Git's from one take to the next, and a sharp line at 2.0 failed it in one of
four. Each fix removes its entries. Like the speed rows, they are measured only
in a performance block (`DEN_PERF_ROWS=1`).

A warm `status`'s memory is gated in bytes instead, by `tools/status-faults-test.py`
(Linux only): the most that den holds between its first look for the repository
and the first write of its result, counted at the C library's allocator by
`tools/status-window.c`, which is preloaded into the unchanged den. The bound,
1,160,888 bytes on both tiers, is the measure plus half a 64 KiB chunk, so one
chunk more fails it. The count does not depend on the host. The page faults of
the same run are printed beside Git's as a report: they count the loader and the
kernel's mapping too, and moved by 4 between two hosts for one binary (den#540).
After a move of the toolchain the bound is measured again by the rule the test
states, never raised by hand. A rise of less than half a chunk still passes.

Every peak read through `tools/minimal-parent.c`, den's and Git's alike, is read
with the measured program's own file evicted from the page cache just before it
starts (`--evict`). A peak counts the file pages the kernel maps in, and it maps
more of a file the cache already holds, so the same den binary read up to
1.2 MiB apart on Linux by its cache state alone (den#192).
`tools/measure-prepared-test.py` fails when a tool starts the parent without
`--evict`, or when the parent leaves the file cached.

Each ceiling is set from the record host's measurement: the lowest half step
at or above the row's headroom times the guardband times the measured ratio,
and never under the table's target of 3 (`ceiling_for` in
`tools/speed-measure.py`; every row prints the ceiling its take would set, as
`proposed=`). The headroom is a fifth. The four short rows have their own,
their band: the spread between takes measured with their sampling, rounded up
to a twentieth and never under a fifth. Seven takes on two core sets on
2026-11-21 spread them by at most 11% (`tools/speed-band-takes.json`), so
their band is also 1.20 and no ceiling moved. Rows den already runs within 3
times Git stand at 3. The rest stand where den is today: warm `status` in the
native build at 3.5, `diff --cached --quiet` at 3.5 to 4, warm `diff --quiet` at
3.5 in both builds (Git answers in about
0.6 ms; den's fixed start-up costs show), and warm `pull` in the native build
at 4. A change that makes a row faster lowers its
ceiling by the same rule in the same change; a ceiling rises only with a stated
cause. `tools/speed-band-test.py` holds the rule, the sampling and the band to
the recorded takes.

`tools/pull-scale-test.py` (in `tools/check-porcelain`) pulls into a
generated repository of 10,500 files in 5,000 directories, with 5,000 commits
in 44 packs, beside the pinned Git: already up to date, a fast-forward and a
merge. Each pull is bounded in CPU time and peak memory, and prints den's and
Git's user and system CPU and the ratio of their CPU in the same take. The
ratio is a reading, not a bound: it moves with the kind of core a take runs
on and with the share of a pull spent in the kernel, so a bound on it waits
for held readings. Two rows count the work a pull's size used to make
quadratic. `index-trees-compares` bounds the directory comparisons that
building the index's trees makes, at two per file and level. It now walks
the directories the entry before left open; it used to compare each entry with
every directory made so far (51 million comparisons for these 10,500 files).
`mergetree-at-compares` bounds the path comparisons a merge plan's lookups
make, at two per lookup per level of a binary search; each lookup used to
scan the side (276 million for this merge). `index-trees-root` and
`mergetree-at-plan` check that the faster search builds the same trees and the
same plan.

Before it plans, a merge, cherry-pick or revert finds which files differ between
the trees it compares. Those lists are in path order, so den follows them side
by side, at about three path comparisons an entry; it used to search each list
for each entry, about 43 comparisons for three trees of 10,500 files.
`tools/mergetree-leaves-test.py` bounds that work and pins the result for lists
that are out of order or repeat a path, which are still searched.

An index names the tree of each of its directories, and a merge, cherry-pick or
revert needs those names for two indexes: the one it reads and the one it
writes. It now builds each index's trees from the entries once; a clean
cherry-pick used to build them seven times. Later steps take the names from the
index's own record, only after the build has shown that the record is right for
those entries or the file holds exactly the bytes just written.
`tools/replay-trees-test.py` counts the builds, and checks that a wrong record,
an index changed by someone else between two steps and a tree that has gone
missing are all still noticed.

When comparing two trees for a fast-forward, den reads an unchanged top-level
subtree once. It reuses the first walk's entries only if the directory has the
same name and object id. `tools/pull-ff-tree-test.py` checks a 12,000-file
pull that changes 60 of 1,000 top-level directories. The comparison reads
5,001 trees on the old side and 301 on the new side, down from 5,001 on each.
The test compares both complete file lists and the resulting checkout with
Git. These are object counts, not a claim of near-Git speed.

A merging pull did the same work over again in three places. The merge
compared three trees (ours, theirs and their base) without that reuse; it now
reads each later tree's unchanged top-level subtrees from the first. It
scanned the whole work tree five times: for the check that nothing is
changed, for the check that nothing is staged, for two transitions of the
index and for the safety check between them. It now scans twice: once for
both checks and the first transition, and once for the safety check and the
second, as a fast-forward already did, since nothing writes the work tree in
between. And the merge walked for the merge base the pull had just found; it
now takes the pull's. `tools/pull-merge-work-test.py` counts all three on the
same 12,000-file layout with one local commit: 2 scans (from 5), 1 walk (from
2) and 5,303 tree reads (from 15,003: 5,001 for ours, 301 for theirs and 1 for
the base), and checks the pull against Git's. These too are work counts, not
speed claims.

The warm `diff --quiet` row of the native build rose from 6.5 to 7 for the
spread between takes on a row whose Git side is about 0.6 ms of CPU: three
takes on two core sets read 4.89 and 5.57 (den at 54dc6c8 and at 4f73a20) and
5.93 (den at d7927e2, which also carries den#146's changes to object reads),
and the last fails 6.5 once the guardband applies (6.52).

The rows are timed only where the clocks can be trusted. A record taken on the
record host holds a block of cores alone and declares it with
`DEN_PERF_ROWS=1`; there a row over its ceiling fails the leaf by name. Hosted
CI shares its runners and never declares it: the leaf then prints
`NOT MEASURED` for each row and exits 0, which is not a pass, and
`tools/speed-rows-test.py` (run by the leaf everywhere) fails if a workflow or
the container wrapper sets the switch.

Inside that container, with `DEN_GIT` set to the pinned built Git:

```sh
tools/env COMMAND ARGS...          # fixed identity, dates, locale, hooks and HOME
tools/corpus target/corpus --prove-twice
tools/check-config
tools/check-index
tools/check-ignore
tools/check-worktree
tools/check-commit
tools/check-blame                  # immutable original/new loose/packed fixtures
tools/check-stash                  # stash/notes complete state, loose/packed, client, checked units
tools/check-revision               # loose/packed grammar and independent clients
tools/check-history
tools/check-refs
tools/check-merge
tools/check-replay
tools/check-pack                   # after corpus and inherited client builds
tools/check-pack-write             # after check-pack/check-stash; interop, sizes, commands and corruption
tools/check-wire                   # file/git peers, received streams and configured porcelain
tools/check-porcelain              # remote/tracking, typed push, leases, pull and checked units
tools/check-ssh --host PEER --peer-root OWNED_PINNED_FIXTURE # live system-SSH leg
tools/check-housekeeping           # closure, verified retirement/recovery, validator and checked parser
tools/check-delta
tools/check-rename
tools/check-diff
tools/check-diffbinary --reviewed-body --with-cli
tools/oracle                      # parity, shape and named not-yet rows
tools/oracle --filter status       # empty selections are errors
tools/oracle --strict              # fails while named not-yet cases remain
```

The gates include external-package clients, real filesystem operations,
index lock contention, ref CAS/lock collisions and injected failures, command-state snapshots,
ignore precedence and diagnostics, fixed dates/messages, object interop and
full repository-byte comparisons. Formatting/date API comparisons are not a
claim of CLI stderr/exit-status parity. A checked result means the JSON verdict
from `wolf conform-run --checked`, not merely a successful process exit.

The expanded main matrix contains 190 cases: 183 parity requirements, 6 named not-yet and
one version-shape check. Generated diff, similarity, pairing and application
matrices are reported separately, in the gate's evidence artifact; their explicit
representation/alignment differences are never added to the parity count.
History has a separate exact command/state matrix on native and release,
bounded actual-checked units and an independent package client. The inherited
diff exceptions remain separately counted. Module/prose changes use final-head local gauntlet and plant evidence;
cross-cutting changes retain the labelled CI gate described below.
The gauntlet also publishes a generated-input plan; operational pruning retains
every input named by a remaining leaf, including the strict binary-report client.
Object, pack and protocol algorithms have no Git, Python, zlib or OpenSSL
implementation dependency. The file transport starts the selected remote service
executable: Git's service by default, or native den service probes through
`DEN_UPLOAD_PACK` / `DEN_RECEIVE_PACK`. There is no shell command parser in den.
The self-hosted file tests run with empty `PATH` and `GIT_EXEC_PATH`. Shipped wolf
code uses wolf-std and the provenance-marked SHA-1 code from boreutils.

## Corpus and comparison rules

The corpus now defines 16 repositories: the original nine object/history
fixtures plus ignore, staged rename, modes/symlink, unborn, amend, index-v4 and
edited-rename states. `tests/cases.json` currently defines 190 main cases.
The main classifications are stated above. The generated config,
index, ignore, worktree, commit and diff matrices run separately.

Every compared repository file is included. The `loose-object-raw` comparison
checks uncompressed object bytes, OID, framing and checksum with valid,
size-bounded compression; it does not require identical deflate streams.
Other bytes remain exact, except six inode/time index words may be compared
canonically only after each is independently proved against that tool's own
worktree stat. Mode, uid, gid and size are never normalized. Neither ignoring
the index nor accepting a recomputed checksum is such a proof.

An expected not-yet refusal is not a parity pass or a reviewed difference.
[Review records](tests/review/README.md) bind the complete command result and
repository state to a specific case; there are no wildcard exclusions.

## Repository and command limits

The SHA-1 store reads and writes loose objects and pack-v2/idx-v2 pairs.
Binary object/tree names are preserved, but filesystem path arguments
remain UTF-8 `str`; raw non-UTF-8 OS paths have named upstream limitations.
SHA-256 IDs are representable, but SHA-256 repositories are refused before writes.
GC expiry/reflog/ref-packing policy, on-disk thin packs, multi-pack-index, bitmaps, alternates, linked worktrees
and unstaged revision forms remain unsupported. Submodules are supported within the bounds under
"Submodules" below.
`log` accepts inclusions, `^REV` exclusions and two-/three-dot sets. `diff` treats
a dotted range as endpoints, with one merge base required for three-dot. Other
consumers take single objects (or explicit lists of single objects), not sets.
The history walk is timestamp-ordered with stable parent-order ties, duplicate
suppression and a first-parent option. See the explicit grammar in MAP.

Revision inputs are limited to 4,096 bytes, 256 suffixes and 10,000 ancestry
steps; a peel visits at most 64 objects. Tree paths preserve raw bytes in the
public API; OS argv remains UTF-8-limited. Numeric reflogs and `@{-N}` are read
without mutation, including branch-aware previous checkout for switch/checkout.
Date/message/index selectors, parent-set shorthands and upstream/push tracking
revision suffixes are refused by name; branch tracking configuration is supported
through the bounded remote/push/pull commands. Ref ambiguity warns and follows the documented search
order. Prefix disambiguation honors a consumer's object-kind requirement: a
unique commit-ish candidate can satisfy `log` even when a blob shares its prefix.
Untyped consumers retain the ambiguity and its candidate diagnostics.
The grammar gate compares 366 command results and 98 independent-client results
across loose and packed fixtures per native/release tier, with sixteen separate
named scope captures and an actual-checked parser program. Reads preserve every
repository/worktree file, including a foreign index lock and dirty worktree.

TREE and REUC index extensions are validated and preserved. UNTR, FSMN, IEOT,
EOIE, split-index `link`, sparse-index `sdir` and unknown extensions are refused
by name. Higher merge-stage entries can be read and written. Resolving or deleting
them through `add` records the original stages in REUC; unrelated higher-stage
`rm`/`mv`/restore operations remain refused.

An index's cache tree can name HEAD's trees over an entry with a staged change,
if another program wrote it. A merge or a switch keeps such a change staged or
refuses, and `rm` refuses. `cherry-pick`, `revert` and `rebase` always refuse:
their commits are made from the index and would include it. Git completes them
when the change is in a file they do not touch
([review](tests/review/hidden-edit.json)).

`restore` and `checkout` of paths look at every path before they change the first
one. Where a file is to be written and a directory stands in its place, an
untracked or ignored file in that directory makes them refuse and name it. Git
deletes that file without a word, and its content is stored nowhere: den keeps it,
on purpose ([review](tests/review/refuse-first.json)).

An index is read as Git reads it: its structure is checked, but its trailing
checksum is not. An index Git wrote with `index.skipHash` (twenty zero bytes in
place of the checksum) reads like any other. A damaged index whose structure
still parses is read as Git reads it, for example one with a flipped bit in an
entry's stat words. `fsck` refuses it with Git's lines and exit 128, as Git's
does, and accepts the zeros. den's writes compute the checksum even where
`index.skipHash` is set.

Config parsing handles quoting, escapes, continuation and precedence, but
`include`/`includeIf` are named refusals. Config supports `--get` and legacy
set, `--add`, `--unset`, `--unset-all` and `--replace-all`, with `--local`
(the default), `--global` through HOME and `--file`. It preserves unrelated
comments/lines and modes, writes an exclusive lock, rechecks the original bytes,
syncs and atomically renames. Existing file symlinks keep the link and update
their referent; dangling links and nonregular destinations are refused by name.
System writes, worktree scope and value-pattern/
regexp edits remain named unsupported options. Remote/tracking editing retains
its separate continued/CRLF/BOM, inline-assignment and multiple-URL limits.
Diff implements literal, top, icase, glob and exclude
pathspecs; other commands retain their earlier literal-path limits. Attribute
pathspecs, filters, non-false `core.autocrlf`, nonempty templates/hooks,
signing and user editor execution remain unsupported. Ordinary diff, `log -p`,
`log --stat`, `show` and combined merge diffs share the worktree attribute policy.
Attributes resolve per path and per field in Git's precedence order (root to
leaf, then `info/attributes`), with the `binary` macro expanded in place so a later
field overrides it; a missing worktree attributes file falls back to its index
blob. Pattern matching decodes quoted patterns and honors ASCII `core.ignorecase`.

On LF-native systems, `text`, `text=auto` and `eol=lf` are accepted while they
change no content bytes. Matched regular text bodies containing CR-LF refuse by
attribute and path before staging or replacing files; this first step does not
normalize line endings. These checks apply when a body is read. `text=auto`
preserves binary bodies using Git 2.56.0 byte
statistics over the whole content, including NUL, lone CR and control-byte
density. Forced `text` and `eol=lf` without auto still refuse CR-LF. A specified
`text` wins over the legacy `crlf` attribute in either order; `-crlf` alone acts
as `-text`. `-text`, `-eol` and `-filter` keep raw bytes, including CR-LF.

`binary`, `-diff` and `diff` decide binary rendering in patches, `--stat`,
`--numstat` and commit summaries as Git does, and so does a configured driver's
`diff.<name>.binary`. An unconfigured diff driver is Git's content-based diff.
The built-in `cpp`, `dts`, `perl`, `python` and `rust` drivers, and any configured
diff driver, refuse by name in patch output only.

Merges, cherry-picks, reverts, rebases and stash applies treat an unconfigured
merge driver (including `ours`) and the built-in `text` driver as Git's default
text merge. `-merge`, `binary` and the built-in `binary` driver keep ours and
record the conflict stages; `conflict-marker-size` sets the marker width. A
configured merge driver and the built-in `union` driver refuse by name, and only
when a content merge needs them. No diff or merge attribute makes status, add,
commit, checkout, restore, reset, clone, fetch, push or `log` without a patch
refuse.

An unconfigured filter driver is identity, as in Git. A configured one (any
`filter.<name>.*` key, `required` included) refuses by name. Driver configuration
comes from den's ordinary configuration: the system, global and repository files
and `GIT_CONFIG_COUNT` entries. Macro definitions remain refused by name. `ident`,
working-tree encodings, `crlf` set without `text`, `eol=crlf` and `text` values
other than `auto` refuse by name when den reads or writes a file they apply to.
Status, diff and ordinary commit take a tracked file whose lstat still matches
its index entry as that entry's blob, whatever its attributes say; only a changed
or racily clean file is read and checked (`tools/attribute-statclean-test.py`).
Worktree commands also refuse `core.eol` other than `lf` or
`native`; pure index/tree history comparisons do not acquire checkout-configuration
limits. `tools/text-attributes-test.py`, `tools/attribute-effects-test.py` and
`tools/attribute-config-test.py` keep exact Git comparisons separate from the
named refusals on both tiers.

Tree transitions preflight incoming attribute sources before publication. Restore
uses selected metadata changes over the remaining worktree/index sources, including
index fallback after a worktree-only deletion. Each attributes file is limited to
1,048,576 bytes; incoming metadata snapshots, including `info/attributes`,
are limited to 16,777,216 bytes.

A requested editor is never launched; the measured
`GIT_EDITOR=false` failure is handled explicitly. Relative dates such as `now`
are refused; deterministic raw, RFC 2822 and ISO/calendar inputs are supported
within the formatting API's stated bounds. A date not given, or given without a
zone, is read in the local zone as Git's C library reads `TZ` (or
`/etc/localtime`): POSIX rules, fixed offsets, zone names and paths, and the
measured lenient readings of malformed values; the few malformed daylight-saving
rules den does not reproduce are refused by name (`tools/zone-test.py`).

Diff's pure `collect`/`render` API does not publish state. The CLI follows
`diff.autoRefreshIndex`: a selected stat-only match triggers refresh of all
unchanged index entries, unless disabled or a foreign index lock prevents it.
Cached/two-object comparisons do not refresh. The gate proves the six permitted
inode/time fields against each tool's own files; modes and sizes remain exact.

A diff compares object ids before it reads anything: it reads the bodies of
paths that differ only. A tracked file or symbolic link whose stat data matches
its index entry, compared as Git compares it (times by whole seconds, the
inode, mode and size), is taken as unchanged without being read; not when the
entry is racily clean (its mtime in the index file's own second or later). The
autoRefreshIndex step reuses the hashes the comparison made. When every entry
was stat-clean and nothing was hashed there is nothing to refresh, and the step
takes neither the index lock nor a second reading of the index, as Git takes
neither. A command that reads objects parses each pack index once, not once an
object: when it starts, or, for a diff of the worktree against the index, when
it first reads a body from the packs, so such a diff of a clean tree never
parses them.

Diff bodies are limited to 1,000,000,000 bytes per file (an object read's
bound, as a checkout's), with any number of lines, and the bodies a diff reads
to 128 MiB (den#145). General edit searches (a patch, a three-way file merge)
keep a budget of 2,000 changed lines, named when reached (`limit: a file whose
line diff passes 2000 differing lines in a patch`, or `in a three-way file
merge`); Git's have none. A stat's counts (`--stat`, `--numstat`,
`--shortstat`, the summary a pull or merge prints after it moves HEAD, and a
commit's summary) have no bound on differing lines: they are a minimal
script's counts, found in space linear in the two bodies (den#105). They equal
Git's `--minimal` counts, and Git's default ones wherever its default diff is
minimal. Changing the contents of more than 2,000 files does not exhaust a
rename budget. Pull and merge already count their changes in the stat; the
following detail pass skips paths with unchanged names and modes. Rename
pools are limited to 2,000 candidates per side when both sides exist.
A commit or pull that only adds or only removes paths has no rename search.
For more than 2,000 edits, commit streams its detail lines after publication
from metadata it checked beforehand. Exceeding a
bound returns a named failure, never an approximate result presented as exact.

A bound that fetch, pull, clone, merge or checkout reaches is a fatal error that
names the bound and its value, exit 128: `fatal: limit: more than 100000
commits in the ancestry walk`, `fatal: limit: more than 134217728 bytes of
compared merge input in one tree` (den#100). A repository with more than 256
packs is read, fetched into, pulled, checked out and merged as Git does.
`tools/limit-census.py` keeps the code those commands run free of unnamed bounds.

History readers never write the index, objects, refs or reflogs. Root patches
compare with an in-memory empty endpoint; ordinary patches reuse the shared
diff collector and renderer.
Every abbreviated name starts at Git's default length when `core.abbrev` is
unset or `auto`: seven digits below 16,384 packed objects, then one more for
each further factor of four (eight from 16,384, nine from 65,536), loose
objects not counted; the fetch and push summary column is padded to two such
names (den#100). That covers diff's index lines, log and show, rev-parse
--short, stash, the ambiguity hint, commit's summary line, status's detached
line, the submodule diff header (by the superproject's count) and submodule
status (by the submodule's), and blame, which prints one more (den#197). A name
then grows while another object's name begins with it, as Git's does, whether
or not the repository holds the object named (a changed worktree file, a
submodule's commit). `core.abbrev` takes `auto`, an integer from 4, or `no`,
`off` or `false` for the full name; den refuses the values Git refuses in Git's
words, without naming the config file and line as Git does, and only in the
commands that print a name.
History caps each object at 16 MiB, discovered commit data and rendered output
at 128 MiB, and the CLI walk at 10,000 commits. With a count (`-n`) and no
exclusion the walk stops after the count plus the skip, so `log -1` reads one
commit of any history. The public walker accepts an explicit node budget. It is
a bounded whole-history reader, not a streaming walk.

Default `log -p` omits merge patches as Git does. `show` of a merge prints the
dense combined diff (`--cc`, the default) or `-c`, with `-U<n>`; `show -s`
renders its ordered parents and message. Combined `--stat`, other pretty formats,
`--binary`, `-m`, `--diff-merges`, `--combined-all-paths`,
`--remerge-diff` and `log -c`/`--cc` stay named refusals. Show-specific
revision limiting, show ranges, history path simplification, graph/topological order,
custom formats, relative/human dates, non-UTC local zones, message transcoding,
mailmaps and tabs after non-ASCII text remain named unsupported surfaces.
Fixed dates include default, short, raw, unix, ISO, strict ISO and RFC forms;
UTC-local variants are measured. UTC rendering needs no zone database; missing
zones, and any `TZ` the C library reads as UTC, fall back to UTC without
changing stored numeric offsets. `--decorate`,
`--decorate=short|full|no|auto`, `--no-decorate` and `log.decorate` render HEAD,
branches, tags and remote-tracking refs. Auto decorates only at a terminal;
the default terminal colour palette and colour-free output are measured.
Custom decoration filters/palettes remain outside this bounded surface.
None of the remaining limitations is a parity pass.

The refs gate separately compares 632 command/state rows per native tier,
with seventeen named unsupported cases kept outside that count, fourteen independent
client checks, and two bounded actual-checked programs. It compares command
output, exit status, objects, HEAD, loose/packed refs, reflogs, index and worktree
state on native and release.
Branch/tag listing patterns, tracking-aware branch display, overlapping rename paths,
merge-mode checkout and orphan branches stay outside
this bounded surface. Explicit unsupported cases are counted separately.

Ref commands share the revision evaluator, including ancestry, peels, numeric
reflogs and previous-checkout inputs where appropriate. Set operands refuse by
name rather than selecting an arbitrary tip. Packed-ref files are bounded at 16 MiB and
100,000 records; a listing is bounded at 4,096 entries. Tree transitions refuse
higher-stage or flagged index entries rather than losing their
metadata. `switch` protects in-progress operations; `reset --soft` refuses an
in-progress merge. Reflog management/expiry commands remain future work.

The merge gate separately measures **132 exact command/state cases**, **12
named not-yet captures**, **1,521 exact three-way file merges** and **84 complete
merge-base sets** on each native/release tier. Independent packages import the
file and graph boundaries; three bounded actual-checked programs cover graph,
markers and resolve undo. The state comparisons include merge files, objects,
reflogs, packed refs, locks, index stages and the inherited per-file stat proof.

The file API follows `git merge-file`'s Myers default. The tree merger does not
silently substitute Myers for `ort`'s histogram policy: when both sides change a
file, repeated base-line hashes and multiple edit hunks on either side are named
refusals. In a regular-file modify/delete conflict, merge, cherry-pick and revert
leave the modified file in the worktree. The index holds the base and the
surviving side, without an entry for the deletion. These commands also accept
one exact regular-file rename on one side when the other side modifies only
unrelated paths. The move must preserve both the blob and its mode. Rebase
and stash retain their narrower rules.

Recursive virtual bases for criss-cross histories, competing or edited
renames, binary conflicts, nonregular tree entries, unborn merges,
annotated-tag messages and dirty/staged true-merge recovery are also refused.
Fast-forward dirty/untracked safety remains measured. Merge, checkout, switch,
reset and the replay commands compare tracked files by their index stat or a
hash taken as the file streams, and never read an untracked or ignored body:
an untracked directory with no tracked path below it is one opaque entry, whose
target paths are looked up by name, so an untracked file in the way still
blocks as in Git; ignored files and directories are left out and overwritten
as Git overwrites them, and are never local changes (den#100). An already-up-to-date
merge does not load unchanged tree bodies; when both tips are identical it
also skips the ancestry walk. Index safety checks and ORIG_HEAD publication
are retained. `revert -m`, sequences,
`--continue`/`--skip` and revert abort are not implemented. Merge editor execution
and the previously named history limits remain open.

The replay gate compares **98 exact complete-state scenarios** and **18 named
scope captures** on each native/release tier, including multi-process resolution
and recovery sequences. An independent importing client checks 136 records per
tier; a bounded actual-checked program covers records, empty policy and the
conservative equivalence checksum. All repository files remain in comparisons.

Replay reuses the same tree/file engine and rename scorer; it does not remove
any merge limits above. Default rebase refuses possible upstream patch equivalence
rather than silently replaying a commit Git would omit. Its conservative
whitespace-normalized net-line checksum is only a refusal filter, never a reason
to drop a commit. `--reapply-cherry-picks` bypasses that preliminary check, not the
merge engine's alignment limits. Empty results are then dropped as measured.

Interactive and apply-backend rebase, merge replay, upstream/branch inference,
a separate branch operand, and editor-dependent continuation remain unsupported.
To continue after resolving a rebase conflict, explicitly commit the staged
resolution with the desired message/author/date before `rebase --continue`.
Cherry-pick dirty skip/abort and foreign `AUTO_MERGE.lock` cases retain named
transient-stat boundaries; no index field is excluded to call them parity.
Recovery refuses a changed original rebase branch or cherry-pick abort tip,
unfamiliar state files and unsupported replay configuration before writing. Replay state files are data, never scripts
to execute. Selected commit data is bounded at 128 MiB, todo records at 16 MiB
and 100,000 entries; each applied step has reclaimable scratch storage.

Commit writes support attached and detached HEAD. Loose refs override packed
records; an unchanged packed tip is not needlessly unpacked. Amend retains
the existing parents and normally its author; it does not change ORIG_HEAD.
Index/ref/reflog publication is not a multi-file atomic transaction. An ordinary
commit can refresh the index before a message/editor abort, whereas `commit -a`
keeps its prepared index unpublished until ref publication succeeds. FORMATS
records these lifecycle differences and the possible earlier object/message
side effects. Unsupported-command refusals must not be confused with rollback
of every ordinary commit failure.

## Embedded repositories

A directory with its own valid `.git` directory or gitfile does not stop
outer commands. It appears as one untracked `path/`, including with `status
-uall`, and is not descended into. Ignore the directory to hide it. An empty
`.git` directory is not a repository; ordinary files beside it remain visible.

`add path`, `add .` and `add -A` record the nested repository's checked-out
commit as a mode-160000 gitlink, with one warning line naming it. This does
not copy its files or create `.gitmodules`; a clone of the outer repository
will not know where to obtain the nested repository. A nested repository
without a commit makes add fail before changing the outer repository. Adding
only a file inside an untracked nested repository is a successful no-op,
as in Git; an ignored parent still produces the ignored-path error. Once
tracked as a gitlink, child pathspecs are rejected.

Checkout, switch, fast-forward merge/pull and stash apply retain Git's
untracked-file protection for files inside an opaque repository. Explicitly
destructive operations such as `reset --hard` and `restore --source` can
replace those files, as they do in Git.

The [named reviews](tests/review/embedded.json) record the shorter advice and
the stronger failed-add preflight. Existing gitlink command limits below
still apply, including the named refusal of porcelain v2 status for tracked
gitlinks. Untracked nested repositories work in every status format.

## Submodules

A submodule takes Git's basic form (gitsubmodules(7)): its repository at
`.git/modules/<name>`, its worktree's `.git` file pointing there, and
`core.worktree` pointing back, written byte for byte as the pinned Git writes
them. `clone --recurse-submodules` and `submodule update` clone each submodule,
check out the recorded commit on a detached HEAD and recurse; a recorded commit
no advertised ref reaches is fetched by id. Relative URLs resolve against the
superproject's remote as Git resolves them, including its edge cases.
`url.<base>.insteadOf` and `pushInsteadOf` rewrite every transport's URL, and
`protocol.allow` / `protocol.<name>.allow` apply as git-config(1) describes: a
file URL the user types is admitted, the same URL inside submodule recursion is
refused (`fatal: transport 'file' not allowed`) unless its policy is `always`.

Status and diff read a submodule's worktree with den's own scan: new commits,
modified content and untracked content, nested submodules rolled up, under the
`ignore` settings of `.gitmodules`, config and `--ignore-submodules`. Checkout,
switch and reset leave submodule worktrees alone, as Git does by default. They
run where branches have upstreams, as every clone's do: checkout and switch
print the upstream lines Git prints, while making a tracking branch, from a
remote-tracking start point or by guessing a remote's branch, stays a named
refusal. `tools/clone-work-test.py` holds a plain clone and these commands to
Git byte for byte over every transport.
`.gitmodules` is checked as Git checks it: suspicious names, values that could
be read as options and invalid values warn or refuse with Git's messages.

A superproject's `fetch` and `pull` fetch submodules on demand, as
`fetch.recurseSubmodules` defaults: a submodule is fetched when a fetched
commit records a commit its repository lacks (`Fetching submodule <path>`);
`--recurse-submodules[=yes|on-demand|no]`, `fetch.recurseSubmodules`,
`submodule.<name>.fetchRecurseSubmodules` and `submodule.recurse` select it.
`pull` merges a gitlink one side moved through and refuses one both sides
moved by name. With `--recurse-submodules` or `submodule.recurse`, checkout,
switch, a hard reset and pull move every active submodule to its recorded
commit on a detached HEAD, refuse first when that would overwrite a
submodule's local changes (unless forced), and empty a submodule the target
no longer records.

`submodule add` stages the gitlink and `.gitmodules`, recording the supplied
URL there and its resolved URL in local configuration. With no path it uses
the URL's repository name. A repository already at the path is added in place:
its gitdir, branch, remotes and local changes are preserved, even with `-b`.
A fresh clone uses the basic layout above but keeps an attached HEAD; `-b`
selects its branch and records that choice in `.gitmodules`. Quoted logical
names, nested paths, relative URLs with or without a superproject remote and
`-f` for an ignored path are supported. Its clone uses the same protocol policy
as recursive updates, so local clones need `protocol.file.allow=always`.

Add refuses unsupported options, `-b .`, reusing a retained module gitdir,
`--force` with a conflicting logical name, symlinked path ancestors,
nonregular `.gitmodules`, unmerged `.gitmodules`, a foreign index lock, administrative or noncanonical
logical names, the `.gitmodules` pathname itself and worktree attributes before changing anything. The ordinary
UTF-8 path, configuration and transport limits still apply. An existing directory
that is not a repository is an error, even when empty. A failed clone leaves no
module metadata; its administrative parent directory may remain. An empty remote
or missing requested branch leaves the clone and gitfile, but no staged gitlink
or `.gitmodules` entry, as Git does. Publication is not a multi-file transaction;
a later filesystem or lock error can leave earlier successful steps visible.

The remaining authoring commands (`deinit`, `set-url`, `set-branch`,
`summary`, `absorbgitdirs`), `push --recurse-submodules`, clone's
`--shallow-submodules`, `--remote-submodules` and `-j`, `update --remote`,
`--merge` and `--rebase`, `status.submoduleSummary`, `mv` of a submodule,
`restore` of a gitlink path, `stash` in a superproject and
`extensions.submodulePathConfig` are named refusals. `tools/check-submodule`
compares every supported form with the pinned Git on both tiers, and its live
rows clone public superprojects of this organisation over https with both
tools (named SKIPs offline).

## Blame boundaries

Blame uses the shared revision evaluator and raw loose/packed object readers;
it never writes the index, objects, refs or reflogs. A whole-file-identical
parent wins before partial matching; otherwise parents transfer lines in their
stored order. Whole-file renames reuse the existing 50-percent rename pairer.
The original bytes are rendered even when `-w` changes comparison semantics.
Without an explicit revision, only worktree contents identical to HEAD are
supported; uncommitted contents are a named refusal.

Changed repeated/hash-colliding lines, reordered common lines and multiple
origin paths for the same commit refuse rather than guess an alignment.
Unchanged repeated content is supported. Function/regex `-L`, moved/copied-line
`-M`/`-C` (all levels), ignored revisions, reverse history, alternate contents,
nonregular paths, mailmaps, attributes, message transcoding, non-ASCII author
display widths and unsupported blame/diff configuration remain named limits.
Porcelain retains raw identity/content bytes; the public path API accepts raw
non-UTF-8 tree names, while argv remains UTF-8-limited.

Bodies cap at 16 MiB, inherited edit searches at 2,000 changes,
and attribution at 10,000 work items with 128 MiB of charged commit/blob,
rename-input and line-position payload. Numeric ranges cap at 256 operands of
4,096 bytes. Rendering caps at 128 MiB and reclaims per-line scratch; the shared
comparison boundary reclaims each edit search's scratch. These are payload/work
bounds, not streaming or peak-RSS guarantees. `tools/check-blame` compares 241 new
and 50 inherited-corpus command/state rows **per storage mode and native/release
tier**, with six independent client rows and ten separately named refusals per
mode. A small actual-checked program covers line correspondence and numeric
ranges. This does not complete M3: all inherited merge/replay and editor
limitations remain open.

## Stash and notes boundaries

A stash entry is constructed before it is published: I records the index over
HEAD, W the worktree of every path the index or HEAD tracks, over [HEAD, I]
(git-stash Discussion). Objects are written first; `refs/stash` and its
always-written reflog follow, then the measured reset (ORIG_HEAD and HEAD's
`reset: moving to HEAD` record). The index is refreshed and written before the
unborn, no-change and lock checks, as the oracle does. Recovery is separate:
`apply`/`pop` merge W into the current index tree through the existing merge
plan (base W^1, labels `Updated upstream`/`Stash base`/`Stashed changes`), then
return changed paths to their previous index entries as zero-stat tree entries
while new paths stay staged; `AUTO_MERGE` names the merged tree. `drop` takes the
reflog lock first, rewrites the following record's old id and writes a loose
`refs/stash` even when its value is kept.

Notes are blobs in a tree under `refs/notes/commits`. Any permitted fan-out is
read; writes use the oracle's measured shape: flat until each of the sixteen
first-hex-digit groups holds two notes, then two-hex directories.
`log`/`show` display the default ref's notes in the default format only.

Named refusals: untracked/ignored snapshots (`-u`/`-a`) and their entries,
`-p`, `--staged`, path-limited push, `--index`, conflicting apply, `branch`,
`create`, `store`, `export`, `import`, `list` log options, `show -u`, `stash.*`
configuration; notes `append`, `copy`, `edit`, `merge`, `prune`, `-F`/`-C`/`-c`/`-e`,
the editor, `--ref`, `GIT_NOTES_REF`, `core.notesRef`, `notes.displayRef`,
`--stdin`, and notes in non-default formats or with patch and stat.
`tools/check-stash` compares 104 complete-state cases (395 intermediate
processes) and 39 named refusals **per storage mode and native/release tier**,
19 independent client rows per mode and a bounded actual-checked unit.

## Packed object reads

Object reads prefer loose objects and fall back to packs only on absence.
An existence check through an opened batch reader needs no body: a packed
hit saves a loose-path probe. On a miss or an index error it still checks
for a loose copy, and reports the error if there is none.
Prefix lookup merges and deduplicates both
namespaces, and writes do not duplicate objects already packed. Multiple packs
and `.keep` files need no special caller behavior. OFS_DELTA and in-pack REF_DELTA
chains reconstruct owned bodies, including forward REF bases.

A pack can appear before its index. While the index is missing, den can
still read loose objects and other indexed packs. Abbreviations use the
visible names. A full object ID not found there still gets a missing-index
error: den cannot prove that the unindexed pack lacks it. Inventory and
housekeeping also report the missing index.

The index's copy of the pack's SHA-1 trailer must equal the pack's own before
lookup results are used. An object read checks neither file's whole SHA-1, as
Git's reads do not; verify-pack, fsck and installation check both.

Opening an index checks only what any use of it needs, as Git's open does:
- its header and version;
- a fan-out that never decreases and stays within the object count;
- its length.

A lookup searches the name's own fan-out bucket, as Git's does, so a name the
index holds outside its bucket is not found.

A read checks the entry it uses:
- an offset of at least 12, inside the pack;
- a large offset the table holds;
- the entry's CRC, by its slot, after the entry is inflated, over the bytes
  its stream used. A read finds an entry's end from its own zlib stream, as
  Git's does, so bytes between entries do not stop it.

An offset-delta base is read at its offset, and its slot, for its CRC, is the
one its rebuilt identity names at that offset. So no read orders an index, and
a base that no index entry names is refused; Git reads such a base at its pack
offset. A bit a stream never reads, flipped, is refused by its CRC; Git's read
does not check the CRC.

verify-pack, fsck and installation check every entry: fan-out against the
names, sorted unique names, the large-offset table used exactly once, every
offset, and no two entries at one offset. Git's fsck passes an index whose only
faults are a name outside its bucket or an unused large-offset entry; den's
refuses it by name.

Each reconstructed entry checks CRC, zlib consumption, sizes, delta instructions
and its independent object identity. Corruption is a named error, not a
missing-object fallback.

Opening an index retains its fixed 1,032-byte header/fan-out table and the
20-byte pack checksum, not the whole index. Name lookups binary-search the
selected fan-out bucket. A single lookup reads that bucket directly if it
fits in 8 KiB. Larger buckets and new batches use two reusable 1-KiB windows.
After 32 reads, a batch shares up to 2,024 pages of 1,000 bytes across its
held indexes. Each page fits 50 whole names. The same pages serve the CRC
and offset checks of offset-delta bases; they never store a verdict. Only
requested pages are filled. Releasing the descriptors invalidates them.
Whole-index scans use 64-KiB windows. `tools/check-index` counts window reads
and loose probes on the 12,000-file `write-tree` fixture.

A command's batch reads try the pack that answered
most recently first, as Git does, so an object stored in more than one pack may
be read from any of its copies. A session keeps at most 64 index descriptors
open, until its reader releases them, so a lookup and an entry's offset, CRC
and name reads open no file. Ordinary opening resolves no entry's offset and
orders nothing. Full verification, or a cached
delta read that needs a base's slot by offset, keeps compact numeric offsets
and slot order. The radix sort uses separate full-width offsets and slots,
not a bit-packed key that limits object count. Full inspection reuses an open
index descriptor and numeric depth metadata, and reports objects in physical
order without an insertion sort. Full verification (`verify-pack`, `fsck`, and
the validation before a pack is installed) rebuilds each object once: it reads
every entry's header first, then walks from each entry with no base down to its
deltas, building a delta only from a base that has passed its own CRC, size and
identity checks. It holds one body per level of the current chain, in buffers
it reuses. A pack it refuses is read again in physical order (in index order for
installation), so the first fault named is the one named before.

An entry's type and size can occupy up to nine bytes, including redundant
zero digits. A continuation into byte ten is malformed. The object-size
guard applies to the decoded size, not the number of digits.

A read takes an entry's header in one read of at most 4 KiB, then its stream in
windows of at most a MiB, each inflated in its own region into one output list.
Full verification (`verify-pack`, `fsck`) walks every entry, so its first read
of each entry is 128 bytes instead, enough for the longest header; only that
first read's size differs. An entry whose size hint lies between 128 bytes and
4 KiB therefore takes two reads there instead of one.
Each window starts at the stream's last whole block, where the inflater goes on
from (`zlib.inflate_resume`), so a window reads again at most the block it
stopped in and a read holds one window at a time. The stream may run no further
than the least of the bytes left before the trailer and the size hint (the
declared size, a sixteenth more and 64 bytes). The CRC is taken window by
window and compared once the stream has ended.

Pack hashing and other file reads use reclaimed 64-KiB offset windows without
mmap.
Compressed entries and reconstructed bodies still use whole-object buffers:
512 MiB per inflated entry/body, that plus a sixteenth and 64 KiB compressed,
64 delta links and three objects' worth of charged reconstruction input/output
per read. These are den bounds, not Git format limits; Git's
`core.bigFileThreshold` instead selects a strategy for large objects.
An inflated entry's output is reserved before any byte is made to the least
of its declared size, a MiB, and 1,032 bytes for each byte of input. Past that
it grows as it is made: doubling to an eighth of the declared size, then to the
size. A false declared size reserves at most a MiB, or eight times what its
stream decodes. An entry over a MiB holds about 1.2 times its size in output
while it is inflated, reserved once, and a MiB of its stream. The index reader
has no application-sized cap on index bytes or object count and no separate
pack-count refusal. The format's 32-bit count and native offset-overflow
checks remain.
Directory enumeration still materializes its entry list and refuses beyond
8,192 entries; a streaming standard-library directory iterator is required
before that guard can go. Directory memory is not constant. The remaining
whole-object, received-pack and command-inventory limits are separate and
unchanged. Ordinary reads check the pack binding and selected entry; full
verification scans the checksums again. No persistent verification cache is
claimed.

`tools/check-pack` checks 2,442 raw objects across 34 oracle-packed fixtures per
native/release tier, plus independent corruption/limit inputs, an importing client,
a bounded actual-checked delta/CRC program, and the existing history, refs, merge
and replay matrices over packed copies. The fixture builder checks that packing
preserves the entire object namespace, including unreachable objects. Existing
M2/M3 refusals and diff representation exceptions remain unchanged.

The same gate runs real-scale index/inventory rows on Linux, on native and
release: a 300,001-object point read held to twice Git's peak memory,
400,001- and 600,001-object indexes, the 524,289-slot ordering boundary,
257 packs with read/count memory comparisons, a real pack over 128 MiB, and
entry-read work measured through the importing probe. Fixture payloads are produced in bounded batches and every result is checked
against Git. Gate-wiring rows hold both tiers, failure propagation, and fresh
record directories that another user can read. Platforms without the scale
driver's address-space limit print explicit, unmeasured SKIPs instead of a
constant-memory claim.

A pack whose object's stream is damaged goes through every reader (received,
installed, read, read through each session call, inspected), and a received pack
whose delta holds a reserved instruction through delta resolution: nine rows, each
diagnostic held to the one the reader built and read only after other regions have
reused memory, natively, on the release tier and on the checked machine
(`tools/pack-payload-test.py`). A reader builds
its diagnostic inside a scratch region; it is copied out and raised once the
region is freed. `tools/checked-exceptions.json` names the one row the pinned
compiler's checked machine renders differently (`<value>` for the tag); the entry
fails once the pin moves or that machine renders the row correctly.

## Packed object writes

Pack construction writes v2 packs and v2 indexes, with undeltified, OFS or REF
entries. It shares the binary patch encoder, considers ten prior candidates and
caps delta chains at fifty. The in-memory encoder handles up to 10,000 objects,
16 MiB per body and 128 MiB of aggregate input/output. For larger selections,
`repack` and `pack-objects` write a temporary pack incrementally and keep the
index columns in memory. Objects above the delta matcher's 16 MiB budget are
written whole. The reader's 512 MiB object guard still applies. These are
not peak-RSS guarantees.
`pack-objects` accepts a stdin object list and the repository's
`.git/objects/pack/pack` base; that command's stdout transport, thin output and
nondefault window/depth settings remain named refusals. Wire services call the
shared encoder directly; received thin streams are reconstructed as canonical
loose objects rather than installed as thin on-disk packs.

For a complete selection of disjoint packed objects, the writer can reuse
verified entries with `--window=0`, including existing delta chains. The
zero window disables searching for new deltas. `--depth=0` or a zero window
with `--no-reuse-delta` expands the chains instead. `--no-reuse-object`
still recompresses the objects. Repack can keep entire delta chains when
all members move together. These paths use a bounded workspace for sources
whose packs and indexes together fit in 16 MiB. Larger or overlapping inputs
use the ordinary planner and encoder.

Publication writes and syncs an exclusive temporary pair. Newly encoded
objects are validated through the reader; copied entries are checked against
their source indexes, CRCs and canonical identities, and both temporary files
are compared byte for byte with the verified result. Publication then renames
pack before idx and syncs the directory.
Ordinary failures clean owned temporaries. A repeated publication can restore a
missing index after independently verifying the orphan pack against the new index.
This is not a two-file transaction; the writer itself never prunes loose objects.
GC, cruft packs, .keep policy, bitmaps and multi-pack-index remain unimplemented.

The writer gate checks 61 source fixtures in three modes, 15,207 object reads
per native/release tier, and all-object Git verification after isolating the new
pack from loose and older packed copies. Pack bytes need not equal Git's:
compressed OFS packs measure at most 1.025967 times Git's size and REF packs
1.399425 times, against a 1.5 ceiling. REF has limited headroom. No-delta mode
is gated against Git explicitly given `--window=0 --no-reuse-object` (maximum
1.054644); its similarity/default-Git ratio of 12.254789 is retained separately.
Publication failure/corruption tests and a real fifty-link chain are separate
from the bounded actual-checked delta program.

`verify-pack -v` renders the validated physical object listing and chain-length
histogram. `count-objects -v` reports actual allocated loose blocks and pack/index
sizes without hashing pack payloads or retaining every packed object name.
Its metadata counting path has no fixed pack-size or loose-object-count cap;
stat's allocated blocks are 512-byte units, converted to KiB only for display.
Unavailable allocation metadata is a named refusal. `fsck --full` checks
objects, typed links and HEAD/ref/index/reflog roots without writes. It stores
object names once and uses numbered links, without a fixed object or link count.
There is no aggregate payload cap. Object reads still have den's 512 MiB
limit. The 16 MiB single-file commit-graph limit remains. Repack's separate
root readers still bound ref, index and reflog input, including a 10,000-root
check on reflogs. These are den limits, not Git limits.
A refusal is not a completed check. `fsck` supports
`--no-dangling`, `--no-reflogs` and `--no-progress`. Single-file commit graphs
validate chunk framing, fanout, object names, parent edges, checksums and object
database metadata, including corrected generations. Missing objects, corrupt
loose headers/hash paths, wrong tree types and invalid roots have measured
bounded diagnostics. `fsck --full` lists multiple dangling and missing objects
in object-name order, after any two-line broken-link records ordered by target.
Git can print the same objects in different orders depending on their storage.
A dangling tip alone is not an error. A missing object breaks connectivity only
when reachable; `--no-dangling` does not suppress missing-object errors.
Malformed refs and unmeasured diagnostic combinations remain named;
split/Bloom graphs and strict/configured checks are also refused. The main packed
fsck fixture now requires exact parity. No M4 completion is claimed.

Housekeeping separates reachable selection, pair construction, verified publication
and removal. Roots include refs, HEAD, both reflog endpoints and the index, including
valid cache-tree records. `repack -a -n -d` retires only redundant packs;
if an old pack has unreachable objects outside the replacement, it refuses before
publication. Add `-k` to retain every old packed and loose object. Incremental
repacking, `-A` and server-info updates remain named refusals. Without `-q`,
repack writes what Git writes in a pipe: nothing, or `Nothing new to pack.` on
stdout when it writes no new pack. On a terminal, or with `--progress`, it shows
its progress: the existing packs verified, objects counted, compressed and
written, and the new pack verified.
`gc` remains separate and unsupported: repack never expires reflogs, packs refs,
prunes unique unreachable objects or writes a commit graph.

Repack copies stored entries from every source pack instead of compressing
those objects again. It copies each selected object once, choosing a whole
entry or a delta whose base it also copies. If several packs hold the same
object, it chooses a shortest available chain, at most 50 deltas deep. A REF
delta keeps its header. An OFS delta follows its base in the new pack, with
the distance rewritten for its new place. The compressed bytes stay unchanged.
Loose objects, including those also packed, and deltas that cannot be copied
are encoded after the copies. If one pack holds everything and every entry
can be copied, the pack keeps its name and nothing is retired.

Each copied entry's CRC is checked against its source index as it is read.
Each contributing pack and index must still be the files inspected at the
start (same type, size, mode, owner, inode and times), or repack stops before
publication with "pack reuse source changed". The new pack is validated in
full before publication and read back after it, as before.

Every replacement is read back before retirement. A synced retirement record
allows a repeated repack to finish interrupted pack/index removal after verifying
the replacement again. The replacement is read back once per retirement, not once
per old pack: before each old pack's removal its pack and index must still be the
files that were read back (same type, size, mode, owner, inode and times), or
retirement stops with "repack retirement replacement changed" and keeps the record
and every remaining old pack. The identity check reads no bytes. A write that keeps
the size and inode within one tick of the file system's ctime clock after the pack's
install, or decay of the stored bytes, is no longer caught before the next removal;
prune-packed, which the same repack runs after retirement, reads every remaining pack
back whole and names it then. An incomplete or foreign record is preserved and refused;
foreign temporary files are never swept. Interrupted retirement can leave an old
index without its pack, so ordinary den reads may refuse until repack recovery.
The new pair remains independently readable; this is not a multi-file transaction.
`prune-packed` verifies packed copies before removing loose duplicates and removes
empty fanout directories. Its dry run preserves raw directory order within each
hex prefix; both tools are compared on one immutable physical fixture.

The housekeeping differential has 56 exact command/state rows and four separate
unreachable-retirement refusals per tier. Validator tests add 41 exact immutable
commands and three independent metadata clients. Five interruption phases,
foreign files, repeated cleanup, orphan publication, a replacement written in place
or removed between two removals or written after the last one, the CLI's repack
never holding on the probe-only seam, and bounded actual-checked
parser tests have separate witnesses. The larger repetitive/binary/mixed writer
fixtures retain the original REF 1.399425 headroom warning and every 1.5 size gate.

## Wire protocols and transport bounds

The wire layer uses binary-clean pkt-lines, protocol-v2 capability advertisement,
`ls-refs`, and `fetch` with want/have/done and multiplexed pack data. Text writers
emit LF; readers accept the optional missing LF required by the protocol. Push
uses Git's documented receive-pack framing, capability negotiation and per-ref
status, not an invented v2 push command.

Receiving, serving and pushing validate no author, committer or tagger line,
as Git's defaults do (`transfer.fsckObjects` is false): any identity Git
clones, den clones. A configuration that asks for Git's object checks
(`fetch.fsckObjects` or `receive.fsckObjects`, else `transfer.fsckObjects`,
set true) is refused by name, since den does not run Git's full check set.
Tree paths and tag names are still checked on receipt. `fsck` reports
identity lines with Git's message ids and text.

Supported command forms are explicit:

```sh
den clone -q --bare file:///absolute/source.git destination.git
den clone -q git://127.0.0.1:9418/source.git destination
den fetch -q URL refs/heads/main:refs/remotes/origin/main
den push -q --force URL refs/heads/main:refs/heads/main
den push -q --atomic URL HEAD:refs/heads/a HEAD:refs/heads/b
den remote add origin file:///absolute/source.git
den fetch --prune
den push -u origin main
den push --force-with-lease=refs/heads/main:EXPECTED_OID
den pull --no-rebase
den pull --rebase
den clone -q --upload-pack=/owned/fixture/upload ssh://HOST/owned/repo.git destination
den daemon --enable-receive-pack /dedicated/export/base 9418
```

Clone with no directory clones into the URL's "humanish" name, as git-clone(1)
derives it for every URL form den speaks (`NAME.git` for `--bare`); a guessless
URL refuses as Git does. The destination may be an existing empty directory,
which a failed clone empties again and keeps; anything else at that path refuses
with Git's diagnostic. A clone of an empty repository prints Git's warning.
Clone's operand errors (none, or more than two) are named refusals. Normal
checkout uses the existing verified worktree/index transaction; bare clone
preserves the selected HEAD and branch/tag refs. Fetch by URL accepts one fully
qualified source/destination refspec, with `+` or `--force` for deliberate
rewrites. Fetch of a configured remote takes explicit refspecs as git-fetch(1)
does: full or short sources, one-star globs, negative refspecs, `tag NAME`, a
short destination under `refs/heads/`, none at all (FETCH_HEAD only), Git's
fast-forward and tag-clobber rejections, the opportunistic remote-tracking
update and followed tags; `--prune` with explicit refspecs is a named refusal.
`ls-remote` lists over ls-refs on every transport. A clone's memory grows
with its object count at about 1.2 KiB an object (an 80,000-object clone
peaks near 100 MiB), not with its history's square (den#63), and its checkout
parses each pack index once, not once a file, and syncs no checked-out file,
as Git syncs none. Push resolves each source by
gitrevisions(7)'s order and places a short destination against the remote's refs
before inferring `refs/heads/` or `refs/tags/` from the source, refusing as Git
refuses otherwise. Push accepts explicit refspecs, deletion and
force; local fast-forward/tag checks precede transmission, and receive-side policy
and expected-old-id checks precede reference publication. Outside `refs/heads` and `refs/tags`, unforced updates require both values to
peel to commits and fast-forward; distinct tags of the same commit are allowed.
Changed tree/blob values require force. Branches always require commits, even
when forced; tags reject replacement without force. The measured receiver
refuses remote updates to `refs/stash` as `funny refname`, including forced
creation; local stash storage is unchanged. Failure diagnostic text
and the remaining porcelain spellings are not general Git CLI parity claims.

The daemon serves one connection on IPv4 loopback, requires
`git-daemon-export-ok`, checks canonical repository and administrative paths
against its export root, and enables writes only with the explicit flag. The
transport supports plain `file:///absolute/path`, `git://host[:port]/path`,
`ssh://[user@]host[:port]/path` and scp-like `[user@]host:path` forms up to
4,096 bytes. SSH uses the system executable and an argv vector. The remote
command is the program word and the single-quoted path, as Git sends it: a plain
program word (letters, digits and `._/+-`) goes bare, because a service that
parses the command itself, as GitHub's does, refuses a quoted one; any other
`--upload-pack=`/`--receive-pack=` value is a literal executable and stays quoted.
Percent-escaped paths and IPv6 SSH forms remain named limits. TCP operations have 30-second deadlines; local and
SSH services use mapped byte pipes. An sshd that does not accept GIT_PROTOCOL
serves protocol v0, which den refuses rather than falling back. The live fixture
uses explicitly selected owned wrappers exporting protocol v2, not sshd changes.

Receive-pack currently requires a bare repository. Atomic receive is advertised
only without the unimplemented reflog policy. It locks every target and
`packed-refs`, preserves old values in a packed snapshot while removing equivalent
loose shadows, then publishes all new values with one `packed-refs` rename.
Precommit failure preserves every logical old value. This is not a reflog
transaction, crash-lock recovery or concurrent reader snapshot-isolation promise;
a postcommit directory-sync failure is reported separately from the committed
logical result. Non-atomic requests retain per-ref outcomes.

Clone and fetch stream the response's packfile section to a temporary under
`objects/pack` as it arrives, as `git index-pack` does (den#61): no
response, HTTP body or pack is held in memory, and there is no whole-pack cap.
A failed write refuses by name and removes the temporary. The pack is then read
back by offset. Each entry is inflated into a buffer reserved to its declared
size, and its CRC-32 and the pack's SHA-1 are checked over the same bytes.
Deltas resolve depth-first from the whole objects, with the bodies on the
walk's path bounded at 96 MiB (Git's `core.deltaBaseCacheLimit` default); a
deeper subtree is revisited from its own reconstruction. Objects cap at
512 MiB (`limit: a pack object larger than 536870912 bytes`), counts at
400,000 and delta depth at 64. The reader no longer has a separate pack-count
cap, but the 8,192-entry pack-directory guard remains as described above.
The fetch asks for no thin pack, so the received pack is self-contained. Its
idx v2 and its reverse index (`.rev`, which Git writes by default) are written
and installed with it: a clone keeps the pack, as Git does,
and so does a fetch of 100 objects or more (`fetch.unpackLimit`'s default); a
smaller fetch is rebuilt into loose objects one at a time. Peak memory follows
the largest object, not the pack: at most about 64 MiB + 96 MiB + 5 times the
largest object, measured by `tools/large-pack-test.py` under a hard
address-space cap. The selected closures are checked before refs change,
typing blobs from the received pack's own table without reading them. An
object the received trees name that the repository already held is typed from
its pack entry's header (a loose one is read) and is not read again: a fetch
does not re-verify packed objects the repository already held, as Git's does
not, and `fsck` checks every object. Objects a fetch receives are checked as
before; `tools/fetch-damage-test.py` damages one in transit and holds a pull
to a refusal that leaves the repository as it was.

Serving, pushing and receiving a push have no object count (den#73). The
closure to send is walked through one reader, whose cache rebuilds each base
of a delta chain once (Git's `core.deltaBaseCacheLimit` names the same idea),
with hashed sets and each object kept as its name's bytes, a type code and a
size. Commits, trees and tags are read for their links, each once. A file has none:
its type is taken from its pack entry's header, a delta's from the end of its
chain, or from the start of its loose file, and its content is not read (den#532),
so damage in it is found when the pack is made, before anything goes out. The
packs stay open for the whole count. What a server receives is still read whole.
The pack is then written to a temporary under `TMPDIR` and sent from the
file in windows. An object that lies in a local pack is copied as its entry lies
there, a delta too when its base is sent; only the base's distance or name is
written anew (den#532). Every other object is made, one at a time, each tried
against the last ten of its type; for the first one of each path the newest
copied version of that path joins them. A copied entry is held against the CRC-32 that
its pack's index keeps and is not inflated: what the index says of an entry is
what den vouches for. `den fsck` checks identities, and the receiver computes
every name and refuses a pack that does not fit. An entry with a wrong CRC is not
sent: den makes the object from another copy, or ends before anything goes out.
A push leaves out what the remote's advertised refs reach: commits are
read newest first from both sides until only the remote's are left, and the
trees next to the new commits name the rest (den#522). A fetch that den serves
leaves out what the client has in the same way. What is missing here is
passed over, and a shallow remote is sent everything; the packs are never thin.
A pushed pack goes through the same streamed indexer as a fetch's
and is kept as a pack at 100 objects or more, as Git's receive-pack keeps it.
The rows clone, fetch, push and serve 50,000 objects and i3's public history
(41,341 objects) with the pinned Git's result, and hold each den process's
peak memory under 64 MiB plus 1 KiB an object. A push of i3's history from one
pack costs about twice Git's CPU on Linux, half of it for reading and parsing
18,000 trees; the remaining bounds and their reasons were written up with den#74; that note stays in the
history at commit 3281f37.

`pack.decode`, the whole-stream decoder, remains for its own callers (and a
thin pushed pack) with its bounds: 16 MiB per body, 128 MiB of stream and of
charged payload and 64 delta links, and no count bound (den#73). Thin streams
are never stored as thin on-disk packs.

`tools/check-wire` exercises native/release peers in both directions against the
pinned Git services and daemon, native self-hosted services without external tools
on PATH, normal checkout, force/policy/atomic outcomes, explicit atomic failure
phases and actual-checked pure parsers. A separate received-stream family has four
real Git pack modes and thirteen malformed/strict-input cases; it retains complete
process bytes, canonical object comparisons, refs, fsck results and raw streams
under `target/runs/wire-*` and `target/runs/wire-pack-*`. The original 16-repository
main corpus and its 190-case classification remain separately counted.
Shallow/filter/URI fetches, arbitrary unadvertised wants, hooks, non-bare receive,
atomic reflog policy, linked worktrees, SHA-256 repositories, broader configuration
and remaining porcelain/error-output parity are not complete. No M5-complete
claim is made.

### Smart HTTP and HTTPS

```sh
DEN_TLS_ROOTS=/path/roots.der den clone -q https://github.com/OWNER/REPO.git destination
den clone -q --tls-roots=/path/roots.der https://host/repo.git destination
DEN_HTTP_TOKEN=... den push -q https://host/repo.git refs/heads/main:refs/heads/main
den clone -q http://127.0.0.1:8080/repo.git destination
```

Clone, fetch and push speak Git's smart HTTP protocol (`gitprotocol-http(5)`):
discovery is `GET …/info/refs?service=git-upload-pack` or `git-receive-pack`,
followed by stateless POSTs. Fetch uses protocol v2 (`Git-Protocol: version=2`,
`ls-refs`, then `fetch` with want/have). Discovery may start with `version 2` or
with exactly the matching `# service=` banner and a flush before it, as GitHub
sends it. Push uses receive-pack with the status report, leases and atomic
pushes where the server advertises them, and side-band-64k demultiplexing.
The dumb protocol, protocol v0/v1 advertisements, mismatched service banners
and unexpected RPC content types are refused by name.

HTTPS runs over the wolf standard library's TLS 1.3 client. The trusted roots
are a file of concatenated DER certificates, named by `--tls-roots=PATH` or by
`DEN_TLS_ROOTS` (the option wins). Nothing else is read: no system store,
`GIT_SSL_CAINFO`, `GIT_SSL_NO_VERIFY` or `http.sslVerify`. A PEM bundle converts
to this form with `openssl x509 -outform DER` per certificate, concatenated.
Certificates are checked against the host clock in UTC, the URL's host name
(SNI and subject alternative names), key usage and the issuer path. A bad
certificate or an unknown root fails with the client's own name for it
(`issuer_mismatch`, `name_mismatch`, `expired`, `not_yet_valid`, `not_ca`,
`bad_usage`, `bad_signature`, …). There is no insecure mode. Plain `http://` is
accepted only for literal loopback addresses, for tests.

Authentication is HTTP Basic. The user is `DEN_HTTP_USER` (default
`x-access-token`), and the token is `DEN_HTTP_TOKEN`, or is read without echo from
the terminal when stdin is one. Credentials are bound to the original origin and
never follow a redirect to another. They are never written to a file, a reflog,
a diagnostic or the recorded rows. A configured `credential.helper` and every
`http.*` setting except `http.followRedirects=initial` are refused, and no
helper is executed. Discovery follows at most five same-scheme redirects; a
scheme change, a changed discovery suffix and any redirect of an RPC are
refused.

Responses are HTTP/1.0 or 1.1 with Content-Length or chunked framing.
Header blocks are capped at 64 KiB, header lines at 8 KiB and fields at 256.
A push is one request with a Content-Length: the commands, then the pack, read
from its file in windows of 64 KiB, so its size has no bound. One of more than
1 MiB is preceded by an empty push, as Git's is, for a server to ask for
credentials.
Discovery, `ls-refs` and push responses keep their caps (140,000,000 bytes at
most), and each read's buffers and TLS records are freed when the read ends.
A fetch response streams a pkt-line at a time through the connection's one
reused 64 KiB buffer, with no whole-body cap. A close-delimited HTTPS body is refused until the
standard library can tell a clean close from truncation (wolf-std#133).
A failed clone removes the directory it created, as Git does.

A server may close a kept connection between two requests. When a read (the
advertisement, the ref listing, a fetch) goes out on a connection that carried an
answer before and not one byte of its own answer comes, den connects once more
and asks again, as Git does. It does not when the answer had begun, when the new
connection ends the same way, or for a push, which den never sends twice (the empty
push before a large one, which changes nothing, counts as a read); Git
asks again in the first and the last of these.

A remote that stops sending is bounded (den#118). Every read of a connection,
plain or TLS, waits at most 30 seconds. A fetch's pack stream also needs pack
data: once the pack has begun, 30 seconds with none ends the fetch even while
the remote keeps the connection busy with keepalive or progress packets (the
empty packets `uploadpack.keepAlive` in git-config(1) sends every 5 seconds),
and before its first byte, while the remote may still be preparing the pack,
the bound is four times that. Each ends with a named line, `fatal: the remote
sent nothing for 30 seconds` or `fatal: the remote sent no pack data for 30
seconds` (`for 120 seconds` before the pack's first byte): exit 128 for clone
and fetch, 1 for pull, and a submodule update reports it as a failed clone.
The failed clone's directory is removed as for any other failure.
A remote that sends its answer a byte at a time is bounded too. The TLS
handshake, a header block, the size line of an HTTP chunk, a trailer, and each
packet that is not pack data must be whole within 30 seconds of its first byte,
or the fetch ends with `fatal: the remote sent part of its answer and not the
rest for 30 seconds`. TLS records that carry nothing count as nothing sent. Pack
data has no such limit, however slowly it comes: a clone over a slow line may
take hours.
`DEN_STALL_SECONDS` (whole seconds, 1 to 86400) is the one setting: it sets the
wait for pack data once the pack has begun, each read's wait and the time a part
has to be whole, and the wait before the pack's first byte stays four times it. With it set, the lines name
the variable instead of a number. Git has no such bound by default: a stalled
remote makes it wait until it is stopped.

`tools/check-http` runs the HTTP units natively, in release and on the
checked machine. It also runs raw-peer and hostile-input rows, TLS rows against
the pinned OpenSSL, memory, redirect, authentication and refusal rows, and
clone, fetch and push against the pinned `git-http-backend` over plain HTTP
and authenticated TLS, and the stall rows: a local remote, plain and TLS, that
stops sending mid-pack (silent, keepalive or progress packets only) for clone
and for submodule update. Two live rows read from github.com:
a small public repository and den's own repository (a pack over 300 MB), each
cloned by den and compared with Git's clone, den's own within its predicted
time and peak memory. Both are named SKIPs without network. A live clone that
makes no progress for 300 s (or half its own time bound, if shorter) is
stopped by the row and run once more; a second stall fails the row by name.
A local row holds that bound against a server that stops sending mid-pack.
When the pinned Git cannot reach the host for one of a live row's reads (its
listing before or after the clones, or its clone: a failed name lookup or
connect), the row waits 60 s and runs once more; a second time fails the row
by name. A den clone that fails while Git's reads succeed is a difference,
never a reason to run again. Local rows hold this against a server that stops
listening mid-row, for these rows and for the submodule clone rows.
Before a row stops a den clone, it prints what den was doing on `WHY` lines: the
clone's growth in each minute, its sockets' receive queues, the TCP counters,
its threads' states, and a stack when `eu-stack` or `gdb` is installed. The last
one names `network slow` (den was waiting and nothing lay unread), `den not
reading` (bytes lay unread) or `unknown`, with the numbers that decide it.
Two local rows hold the first two names, with a slow server and with a den made
to sleep before each read.
den's own bound is the one above (den#118). A third fetches,
pushes and deletes a disposable branch on the repository that
`DEN_LIVE_HTTPS_URL` names, with `DEN_LIVE_HTTPS_TOKEN`, and is a named SKIP
without them. It names that repository only in the environment, as a remote
den reads from `GIT_CONFIG_*`, and checks every child's `/proc/<pid>/cmdline`
for the URL and the token while it runs.

Configured fetch/push cover ordinary scalar URLs and wildcard branch fetch maps,
branch defaults, tracking updates/prune, `push -u` and plain/explicit leases.
Pull selects CLI/config merge or rebase policy and reuses the existing M3 engines,
including conflict state and their existing conservative refusals. Divergence
without a reconciliation policy and ff-only divergence fail before ORIG_HEAD.
Rewritten-upstream/fork-point rebase, octopus selection, broader refspec/config
forms, multiple-URL editing and existing unconfigured local paths remain named
limits. CLI service selectors and remote uploadpack/receivepack values select
literal executables; they are not shell commands. Git runs those values as
shell text, so `$(…)`, a backquote or `;` in `--upload-pack=` runs a command
under Git and not under den.

The portable porcelain gate defines **894 fixture groups per native/release
tier**: 48 remote/tracking, 770 typed update-policy, 48 configured/lease/failure
and 28 pull groups. The typed matrix compares acceptance and resulting refs,
not exact failure text/status; complete raw outputs are retained. Other groups
compare full process results and repository state, with one exact-input-bound
receive-service stderr REVIEW rather than a parity pass. Pure units, review
binding mutations and 12 live Mac-to-peer SSH groups are counted separately.
See MAP for the auto-identity and service-sideband diagnostic limits. These
measurements do not complete M5 or remove any M3 limit.

Owned SSH fixtures accept an explicit `ssh-peer.py --lane` owner; the default
retains the earlier fixture contract. Mismatched owners and paths escaping their
owner's directory are refused before fixture writes. This changes only the test
endpoint, not SSH configuration, keys or the supported wire protocols. The live
SSH leg has no peer of its own; three variables name one:

- `DEN_SSH_HOST`: the SSH peer the live leg connects to (a host name ssh
  resolves). The client refuses any other host before network access.
- `DEN_SSH_PEER_ROOT`: the owned fixture directory on that peer, installed by
  `tools/ssh-peer.py`. The client refuses any other root before network access.
- `DEN_SSH_CORE_LOCK`: read on the peer when the fixture is installed: the
  absolute path prefix of the lock files that reserve its CPU slots. The
  reservation takes `<prefix>-<slot>.lock` (for example `-4-7.lock`), so the
  fixture shares those cores' lock with whatever else uses them. The installer
  refuses to run without it.

`tools/gate-record` runs its `ssh-interop` leaf only when both `DEN_SSH_HOST`
and `DEN_SSH_PEER_ROOT` are set; otherwise it prints a `NOT-RUN ssh-interop`
line on stderr saying which is missing, and every other leaf runs as before.

## Publication order and mixed use

By default den syncs only the packs it writes, as Git does by default (Git's
`core.fsync` default, `committed,-loose-object`, hardens packs only). A power
cut can then lose recent work, or leave a branch pointing at an object that
never reached the disk, as with Git's default. Setting `core.fsync` to a value
that asks for more than packs (`all`, `committed`, `added`, `objects`,
`loose-object`, `index` or `reference`), in any configuration file or for one
command through `GIT_CONFIG_COUNT`, turns on den's ordered syncing, which
prevents both. A component name `git-config(1)` does not define turns it on
too: den never syncs less than was asked. `core.fsync=none` turns off the pack
syncs as well. `core.fsyncObjectFiles=true` asks for ordered syncing;
`core.fsyncMethod` is not read. Working-tree files are not synced in any mode,
and a command that succeeds prints and exits the same in every mode.

With ordered syncing on, every den command that finishes has written its
objects, the index, refs, reflogs and pseudo-refs to disk before it returns, and
the rest of this section holds.

Before den writes a record that names an object (a ref, a reflog line, a
pseudo-ref such as `MERGE_HEAD` or `CHERRY_PICK_HEAD`, the index, or a tree,
commit or tag object), that object is durably findable: the bytes of the file
that holds it are synced, then the directory that names the file (its fan-out
directory, or `objects/pack`), then `objects/`. A sync that fails stops the
command before the record is written, and nothing names the object.

den has always written a new object that way. The rule matters for an object
a command finds or is given instead of writing it: a hash typed on the command
line (`tag NAME HASH`, `tag -a`, `branch NAME HASH`, `checkout --detach HASH`,
`checkout -b NAME HASH`, `reset HASH`, `merge HASH`, `cherry-pick HASH`,
`revert HASH`, `rebase --onto HASH`, `commit-tree`, `mktree`, `mktag`), or
content that `add`, `hash-object -w`, a commit, a merge or a stash finds stored
already. Another process may have linked such an object without yet syncing
its directory; a power cut could then lose the object's name while the new
record survives.

Nothing is synced again for an object read from a record den writes only under
this rule: a ref's or a reflog's value, an index entry, a valid cache-tree
record of the index as read, or an entry of an object already in the store. So
a commit syncs nothing for the trees of directories it leaves unchanged, and
`add` of a file whose bytes its index entry already names syncs nothing for its
blob. A tag, branch or detached checkout of HEAD's commit syncs nothing either.
A merge, cherry-pick or revert secures the commit it is given before it writes
anything, then syncs nothing for the files and trees it takes whole from HEAD,
from that commit or from their base: they are entries of those commits. Only
the bytes its content merge makes are new, and a stored tree that none of those
commits holds is still synced.

One loose object found costs three syncs (its file, its fan-out directory and
`objects/`), one packed object four (the pack, its index, `objects/pack` and
`objects/`); objects found together share their directory syncs. On macOS each
sync flushes the drive. Syncs are not batched across new objects: each new
object keeps its own.

Mixed use: the rule covers what den writes. den makes no promise about what
another program writes or reads. A Git process may tag an object den has linked
and not yet synced, and an index, ref or cache-tree record that Git or an older
den wrote may name objects nobody synced; den believes such a record as it
believes its own. When den names an object another program wrote, it syncs that
object's bytes and name, but does not walk the objects below it.

A fetch, clone or pull secures every tip it may publish (each advertised ref's
object) before it writes any ref or `FETCH_HEAD`: a tip it received is secured
by its own publication (written loose, or in the pack it installed, after which
`objects/` is synced), and every other tip, stored before, is fenced as one
set. Its first write, which empties `FETCH_HEAD` before it connects, names
nothing. `push` secures the commits its remote-tracking refs will name,
and `receive-pack` the commits its refs will name, before the first lock.
`prune-packed`, and `repack -d` through it, secures every pack (its bytes,
`objects/pack` and `objects/`) before it removes the first loose copy that a
pack holds.

## Loose objects and historical measurements

Objects own their binary data and algorithm-tagged IDs. Reads validate zlib,
canonical header/size, full consumption and the independent OID. Tree sorting
uses Git's directory-aware byte order. Generic headers/messages retain unknown
fields and continuations. Commit creation alone applies the measured UTF-8
repair/warning when no non-UTF-8 encoding is selected; explicit ISO-8859-1
preserves the input bytes.

Loose writes use an exclusive temporary, complete write and sync, atomic
no-replace hard-link installation, owned temporary cleanup and directory sync.
Concurrent writers validate the installed winner. Abrupt termination may leave
an orphan temporary, never a partially installed final object. The temporary
name-reuse cleanup race has a dedicated concurrent-writer regression.
`tools/check-objects` covers malformed input, API/checked witnesses, Git interop,
write failures, permissions, races and interruption.

Historical M1 measurements on a Linux x86-64 development host, three whole-object release runs per input
with the first excluded, gave peak RSS at 100,000,000 bytes: random write/read
**787,892/655,276 KiB**; zero write/read **461,368/426,968 KiB**. Doubling 50 MB to
100 MB stayed below 2.7x for each path. `tools/objects-bench.py` reproduces
them, and the raw runs stay in the history at commit 3281f37; they are not a new benchmark
for the current changes or a streaming/large-object checked claim.

## Zlib codec

`src/zlib` is an original RFC 1950/1951 implementation, with no external codec
in the executable. Inflate supports stored, fixed and dynamic Huffman blocks,
32-KiB cross-block history and overlapping matches. It checks framing, trees,
backreferences and Adler-32, reports consumed bytes through the checksum, and
leaves the following stream untouched. Preset dictionaries are refused.

The public API is `inflate`, `inflate_raw`, `deflate`, `deflate_raw`, `adler32`,
`Inflated`, `InflateErrors` and `DeflateErrors`. `List[byte]` carries binary data.
Limits are inclusive: exact-cap output succeeds, another byte returns `limit`;
negative limits return `invalid`. Returned bytes own their storage. Errors are
rows, never intended traps on malformed input.

Encoding supports **0** (stored) and **1** (bounded lazy LZ77, stored/fixed/dynamic
block selection); **-1** selects 1. Every other level returns `unsupported_level`.
The object store accepts `core.compression` and `core.looseCompression` only
at 1 or -1. Levels 0/6/9 have exact named not-yet matrix rows; pack settings
remain outside this loose-only implementation.
The whole-object API is not a streaming pack reader.

The historical M1 codec gate covered 52 independent small vectors, all lengths 3–258 and
every distance range through 32768, native/release cross-tests, four actual
checked programs, 1,067 loose objects and 31 packed entries, and 1,098 den-written
objects read by Git. Nine rebuilt repositories pass Git fsck. Corpus encoded-size
ratios against Git level 1 range from 0.9959 to 1.0068; the 1.25 ceiling is gated.
Each native tier runs 250 deterministic fuzz rounds (1,250 calls); every
malformed result must be a named row. The Adler CI plant failed as intended
in run 40133795581 (closed-unmerged PR #3).

Historical M1 measurements on the same host, three 100,000,000-byte file-driver runs with the first excluded:

| Release operation | Random bytes | Repeated zeroes |
|---|---:|---:|
| Encode throughput | 29.25 MB/s | 157.47 MB/s |
| Decode throughput | 67.04 MB/s | 77.57 MB/s |
| Encoded bytes | 100,015,266 | 138,484 |
| Ratio to zlib level 1 | 0.99985 | 0.31735 |
| Peak encoder RSS | 427,792 KiB | 197,476 KiB |
| Peak decoder RSS | 426,292 KiB | 328,852 KiB |

These are whole-object file read/codec/write measurements, not isolated CPU or
disk benchmarks. `tools/codec-bench.py` reproduces them; raw runs, hashes and
predictions stay in the history at commit 3281f37. Those small checked programs passed;
100-MB file measurements were native-only. These are retained measurements,
not a new performance result for the current changes.

## Measured platform gaps

The full stat record supplies every index word. TCP and subprocess pipes were
observed on native and the actual checked machine. Since the standard library's
public-PKI client (RSA, RSA-PSS, ECDSA P-256/P-384 and path validation to a
root set), HTTPS completes against github.com with a distribution's roots; the
checked machine runs den's HTTP parsers, not a handshake. Non-UTF-8 OS paths, non-creating writable opens,
regex and mmap have the specific limitations listed in MAP; argv[0] is
available since wolf 0.2.36 and den does not read it yet.

The combined index checked unit also exceeds the pinned mem-phase budget.
Five smaller checked probes cover format, flags, trees, malformed input and
stat mapping; all five returned actual-checked `exit(0)` in the full gate. This does
not turn the combined program's `unsupported` verdict into a pass. A retained
compiler reproducer tracks the returned lent-byte-view copy issue separately.

## CI and packaging

Unlabelled pull requests run one cheap job that reports the local-evidence
gate. The `ci` or `full-matrix` label runs the full set: Linux and the
nonblocking macOS field observation. Trunk pushes run that set only when
workflows, CI, shared tools, pins or other cross-cutting paths change, and
leave out the macOS observation when a run at the same commit, over the same
tree, already ran it green (the plan names that run);
module-only pushes run no CI. The nightly and default dispatch still run
the full set. `ci/tiers-test.py` checks planning and final verdicts, and that
`den --version`, `src/wolf.pkg` and the CHANGELOG name one version; a
failed nightly opens or updates a `nightly-red` issue. Portable implementation
measurements use Linux containers. The separate live SSH leg builds on macOS
arm64 and interoperates with pinned Git on a Linux x86-64 host.

The Linux gate's container comes from `ci/oracle.Containerfile`;
`tools/oracle-image` builds that image with no network: every package it
installs is a file of `ci/oracle-inputs.lock`, named by its size and SHA512
from Ubuntu's signed package indexes. `tools/oracle-inputs` fetches the
files first and takes each from the first source that gives exactly those
bytes: the Actions cache; the archive's pool, which holds every version
still current, is mirrored apart from the others and says at once when it
has a file no more; Launchpad's librarian, which keeps every version ever
published; and Ubuntu's snapshot archive. The pool goes first because it
stayed fast and whole through the snapshot archive's outage of December
2026, when the librarian was slow too. A source that fails two files in a
row is asked last until it gives one again; one that answers that it has no
such file has not failed. A file no source gives ends the step with
`FETCH-FAILURE`, exit 75: a fetch failure, not a verdict.

`packaging/den.rb` and `packaging/PKGBUILD` remain **drafts, not published**.
They name a future v0.1.0 tag and have an unfilled source-archive digest. Do not
install or upload them as a release. Neither replaces the system Git or installs
a `git` alias.

## Clean room

Implementation work uses Git's documentation, published specifications and
black-box oracle runs, never Git source, sample hooks/templates, libgit2 or
another VCS implementation's code. [SOURCES](docs/SOURCES.md) lists references.
A documented behavior that disagrees with the binary is recorded with its
reproducer; an unimplemented feature is not silently approximated.

## Licence

GPL-3.0-or-later (`LICENSE`) with the wolf Training Data Permission
(`LICENSE-TRAINING-DATA`). Vendored organisation-owned files retain provenance.
