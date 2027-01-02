# Map

The codec, owned OIDs, bounded loose/packed store and binary parsers underpin the
index/worktree/commit interface and diff. The dispatcher routes the implemented
porcelain, plumbing, diff, bounded log/show, ref commands, merge/revert, replay,
blame, stash, notes, bounded pack commands and the explicit wire commands.
Recursive/complex merges, full replay semantics, gc policy and wider transport policies
remain separate work; M2, M3, M4 and M5 are not complete. Diff's known hunk
alignment differences and binary representation exceptions are explicit below,
not a blanket byte-parity claim.

## Operation observation

`observe.Observer` is a caller-owned numeric sink, separate from the terminal
renderer. Algorithms report a stable phase token, completed count, known total
(or a negative unknown total), and cumulative bytes within the phase through
`observe.event`. Eight opaque integer registers and a function value carry the
sink's bounded state. An event's scratch region retains only scalar register
updates; it holds no object bodies, path inventory or remote messages.

Existing library entrypoints remain silent. Their `_observed` twins take an
explicit mutable observer, so object-store and streaming implementations can
report work without knowing a display style. `observe.disabled` avoids callback,
clock, formatting and terminal work. `observe.clear` makes room for ordinary
output without resetting the operation's refresh clock.

`progress.policy` filters command-scoped switches while retaining ordinary
options, option values and operands after `--`. `progress.begin` applies the
stderr terminal decision and creates the CLI sink. The renderer uses monotonic
time, a shared 100 ms refresh interval, fixed labels and UTF-8-safe clipping.
It uses no background thread, subprocess, terminal mode changes or cursor hiding.
Quiet and redirected automatic runs emit no new progress; forced redirected
runs use ASCII newline records. Existing HTTP sideband diagnostics are separate.

## Modules and lanes

| Milestone | Modules and scope |
|---|---|
| M0 | CLI refusal scaffold, `hash`, probes, oracle/corpus/review harness (den#1) |
| M1 | `zlib`: inflate then deflate, Adler-32 (den#4); `oid`, `object`, `repository`, init/hash-object/cat-file/tree/commit/tag plumbing (den#6) |
| M2 (partial) | `index`, `worktree`, `ignore`, `commit_format`, `commit`: implemented subset (den#11); `delta`, `rename`, `difftext`, `diffbinary`, `diff` (den#12); `walk`, `pretty`, log/show (den#17) |
| M3 (partial) | `refs`, `refcmd`, `worktree.transition`: refs/reflogs, branch/tag/switch/checkout/reset (den#20); three-way merge/revert (den#22); rebase/cherry-pick/sequencer (den#24); `revsyntax`, `revision`, `revset`: shared bounded grammar (den#28); `blame`, `blamerange` and shared `difftext.correspondence`: bounded line attribution (den#30); `stash`, `stashlog`, `notes`, `notestree`: stash and notes (den#32) |
| M4 (partial) | `pack`: pack-v2/idx-v2 reading (den#26), shared delta encoder and verified pair writer; `packcmd`: pack-objects, verify-pack, count-objects, bounded fsck (den#34, den#37), reachable closure and verified repack/prune-packed; gc policy remains named |
| M5 (partial) | `pktline`, `wire`, `transport`, `wiregit`: v2 fetch/ls-refs and v0 receive-pack, file/git/system-SSH peers, clone/fetch/push, configured remote/tracking/leases and M3-backed pull (den#47); `http`: smart HTTP and HTTPS clone/fetch/push with Basic tokens over the standard library's public-PKI TLS (den#65); `pack` received/thin streams and `refs.transaction` logical atomic publication (den#39); broader configuration/transport policies remain named |
| M6 | static build and PAX handoff (later work); optional `git` alias |
| Later | credential helpers, cookies, proxies, HTTP/2, close-delimited HTTPS bodies (wolf-std#133), hooks, worktrees, sparse index, submodule authoring and command recursion, SHA-256 repositories, interactive rebase, bundles and protocol v0/v1 fetch |

The MVP is M0–M3, file/git transports from M5, and M6. Pack reading is available
beneath object lookup; pack construction is separate from housekeeping and transports.
OID design keeps an algorithm and a byte list from the start, never a fixed
20-byte public type. SHA-256 is available in the hash adapter already.

## Daily history and configuration

UTC civil rendering uses the explicit POSIX zone `UTC0`, not a zone-database
lookup for `UTC`. Stored numeric offsets are still applied explicitly. The
local date styles of `log` and `show` use the zone writers use (below), at each
date. `pretty.clock_for(style)` reads it once a command as a
`commit.LocalClock`, which holds a zone file's changes; `pretty.shown` passes
its offset to `commit_format.shown_date`, which stays pure. A `TZ` den does not
read as the C library does is refused by name before any output. The command/ref/reflog
identity boundaries remain shared, with no new reflog-management verb.

Writers take the local zone (den#84) through `commit.environment_identity`:
`commit.local_zone()` reads `TZ` (unset: `/etc/localtime`) into a `LocalZone`,
the spelling `std.time` is given or a named refusal; `commit.zone_reading(value,
dir)` is that choice for a value and zone directory, and `commit.lenient(value,
posixrules)` the pure, measured reading of a value `std.time` refuses.
`commit.local_offset(t)` is the offset in force at t; `commit.wall_instant(w)`
is Git's instant and offset for a zone-less wall-clock reading w counted as UTC
(also the offset of a zone-less `@N`); `commit.offset_text(east)` writes whole
minutes toward zero. `commit_format.read_date(input)` reads a date apart from
its zone (`Reading { seconds, offset, zoned, epoch }`); `parse_date` keeps its
fixed default offset.

History supports `--decorate`, `--decorate=short|full|no|auto`, `--no-decorate`
and `log.decorate`. Auto is enabled only for terminal stdout. HEAD comes first,
with its attached branch folded into the arrow; other allowed refs use the
measured reverse-refname order. Tags peel through the existing object parser.
The command edge adds decoration and the measured default terminal palette;
`pretty.render` keeps its existing pure signature. Custom filters/palettes and
the inherited history limits remain outside this surface. Ref enumeration is
bounded by the shared 4,096-ref limit, tag depth by 64 and tag-read payload by
128 MiB; these are operation bounds, not peak-RSS promises.

`repository.config_update(text, key, value, action)` prepares legacy set/add/
unset/unset-all/replace-all edits, returning owned text and status 0 or 5.
The raw-span scanner shares the existing config grammar, preserving comments,
unrelated assignments and section bytes, including mixed CRLF and continued
values. Quoting follows the measured writer bytes; the parser's backspace
escape and the writer's literal backspace are deliberately distinct.
`publish_config_path` reserves an exclusive lock, rechecks the original bytes,
preserves modes, syncs the complete file, atomically renames and syncs its parent.
`config_destination` resolves existing file symlinks before IO, preserving the
link while replacing its referent; dangling/nonregular destinations refuse by
name. Hardlink observers retain the old bytes after atomic replacement.
A post-rename sync error can leave the complete new file visible. Files remain
bounded at 1 MiB. Remote/tracking edits retain their separate earlier limits.

The config command writes local (default), global and explicit files. Global
selection observes HOME, XDG and the explicit global override. Missing unsets
and multiple scalar assignments return 5, with measured multiple-value warning
bytes. System writes, worktree scope and value-pattern/regexp operations remain
named unsupported options; includes retain their existing refusal.

`tools/day-to-day-test.py` retains process bytes/status, complete input/output
file states and independent index-stat proofs. `check-history` and `check-config`
run the native/release rows alongside the inherited gates; pure config-writer
units also run on the actual checked machine. Date captures explicitly record
whether the system zone database is absent. The dedicated container pass sets
`DEN_REQUIRE_NO_DATABASE=1` (or `--require-no-database`) and mounts empty zone
data plus an empty localtime file. The ordinary CI empty-TZDIR rows do not
substitute for that physical no-database measurement. There are no skipped rows
or normalizations of ANSI bytes, config bytes or unproven index differences.

## Wire API boundaries

- `pktline.header`, `encode`, `decode`, `text`: binary framing with the 65,520-byte
  inclusive packet limit. `Packet.kind` distinguishes flush/delimiter/response-end
  (0/1/2) from data (4), including empty data. Pure decode's `next` is an absolute
  input cursor. Text adaptation preserves everything except one optional final LF
  and rejects NUL/non-UTF-8; binary framing never converts payloads to text.
- `wire.capabilities`, `request`, `fetch_request`, `parse_refs`, `parse_pack`,
  `pack_response`: owned v2 control and sideband boundaries. Unknown capability
  keys are retained and ignored; unsupported object formats are refused by the
  client. Writers canonicalize LF; readers tolerate its documented absence.
  A done response requires the negotiated packfile section; fatal sideband is an
  error, progress never becomes object data. This is not the shallow/filter/URI
  command family.
- `transport.connect(url, service)` returns one owned `Channel`; its descriptor
  fields are borrowed for IO, with explicit `close(take channel)` after use.
  Channels wrap either mapped child pipes or a TCP socket, never a command shell.
  `packet` uses exact bounded reads and kind -1 only for EOF before a header;
  partial headers/bodies are truncated. `message` retains framing through flush,
  returns empty bytes only for clean EOF before a message and rejects the
  stateless-only response-end marker. URLs cap at 4,096 bytes before acquiring
  handles; unsupported encoded paths are named. TCP IO has 30-second deadlines.
- `pack.stream_length`, `stream_refs`, `decode(data, bases)` read complete pack-v2
  streams without an index. Whole/OFS/REF entries and forward REF chains reuse
  the inflater, delta application and canonical hash code. `bases` contains owned
  canonical bodies supplied by the caller; stream_refs also lists internal REF
  bases, so missing local copies are not by themselves errors. Decode resolves
  all entries or rejects unresolved/cyclic bases. Bodies cap at 16 MiB, the
  stream and the charged reconstruction payload at 128 MiB and depth at 64;
  there is no count bound (den#73). These are not streaming or peak-RSS
  promises; fetch no longer uses them, and receive-pack only for a thin pack.
- `pack.receive_begin`, `receive_write`, `receive_abort`, `received_index`,
  `received_install`, `received_body`, `received_rank`, `received_discard`
  (den#67): a received pack streams into an exclusive `objects/pack/tmp_pack_den_*`
  and is indexed there. Pass 1 reads each entry by offset into a window sized
  from its declared size, inflates it into a reserved buffer, and checks the
  CRC-32 and the trailer over the same bytes. Pass 2 resolves deltas depth-first
  with a 96 MiB path bound, revisiting deeper subtrees from a fresh rebuild.
  The idx v2 (`idx_bytes`) is byte-identical to the writer's for the same pack.
  `rev_bytes` writes the gitformat-pack(5) reverse index Git writes by default
  (`pack.writeReverseIndex`). Install reads the idx back through the unchanged
  reader before publishing `pack-<checksum>.pack`, then `.rev`, then `.idx`. `object_limit()` is 512 MiB;
  counts cap at 400,000, depth at 64. `transport.begin_stream`,
  `stream_packet`, `end_stream` read one response a pkt-line at a time, over a
  stream channel or an HTTP body (`http.request_streamed`, `body_read`,
  `body_take`, `body_end`).
- `wiregit.fetch_objects`, `fetch_into`, `clone_repository`, `push`, `upload`,
  `receive`, `serve`: the public peer/data boundaries behind the bounded CLI.
  Clone filters the ordinary HEAD/branch/tag view and uses the existing
  worktree/index transaction. Received packs stream to disk and are indexed
  there (`receive_pack`); a clone keeps the pack, a fetch keeps one of 100
  objects or more and makes a smaller one loose (`publish_received`);
  selected typed closures validate before refs change (`closure_received`
  types blobs from the received table). The shared
  validator's `packcmd.Link` / `links` provide typed graph edges. Ancestry uses
  the same canonical commit-header parser, not a second revision grammar.
- `refs.AtomicUpdate`, `transaction`, `transaction_injected`: bare, no-reflog
  logical transactions. Every target and packed-refs is reserved first. Old
  target values are packed before same-value loose shadows are removed; one
  final packed-ref rename changes all targets. Before that rename, failure
  preserves every logical old value. The boolean result distinguishes successful
  directory sync from a committed rename whose directory sync failed. Explicit
  precommit injections are API arguments, never environment fault switches.
  This does not supply reflog transactions, crash-lock recovery or reader
  snapshot isolation.

`probes/wire-client`, `atomic-client`, `upload-service` and `receive-service`
compile as independent packages. `tools/check-wire` runs native/release peers,
real Git-generated OFS/REF/thin streams, malformed-input immutability and bounded
actual-checked pure programs. Complete process bytes/streams live under
`target/runs/wire-*` and `wire-pack-*`. Quiet success bytes and canonical object,
ref and checkout comparisons are separate; general failure-message/porcelain
parity is not inferred. All inherited M2/M3/M4 refusals remain named.

## Configured wire porcelain (den#47, partial)

`remote` implements ordinary scalar-URL add/remove/rename/list/-v/get-url/set-url
and `branch --set-upstream-to`. Config edits share the repository parser and
preserve unrelated section bytes, reserve `config.lock`, compare the original
file under that lock, preserve its mode, sync and rename. Repeated URL assignments,
continued/CRLF/BOM config, inline header assignments, inherited-only remote
editing and nondefault tracking mappings remain named editing limits. Tracking
rename/remove cover loose/packed refs, moved reflogs and an in-namespace symbolic
remote HEAD; this is not a multi-file transaction or general crash recovery.

Configured fetch uses the existing v2 importer and ref CAS, writes FETCH_HEAD,
resolves the branch remote, updates remote-tracking refs and supports prune.
Configured push resolves ordinary branch defaults, publishes `-u` tracking keys
and accepted remote-tracking updates. `push_reported` accepts bounded, explicit
expected-old leases alongside its per-ref outcomes; `pending` is never an
acceptance. Plain leases derive expected values from the configured fetch map;
explicit values use the shared revision resolver. No-op requests bypass lease
checks, while explicit force or a leading `+` overrides them, as measured.

The typed update matrix covers commits, divergent/forward commits, distinct and
nested annotated tags, trees and blobs in heads/tags/notes/stash/custom/remotes.
Outside heads/tags, unforced updates require both values to peel to commits and
fast-forward; a changed tree/blob needs force. Heads always require a commit;
tags reject replacements without force. The measured receiver refuses remote
updates to `refs/stash` as `funny refname`, including forced creation; local stash
storage is unaffected. Its 770-group typed matrix compares acceptance and refs,
not exact failure text or status; raw outputs remain retained separately.

den#71: `push_specs` became `push_source`, which resolves each source
before any connection by gitrevisions(7)'s `<refname>` order (refused `src
refspec X matches more than one` or `does not match any`, exit 1, with Git's
failed-push line) and records a `PushPlan` (the source as typed, its ref, the
namespace an attached HEAD lends, its id and type, the destination as typed).
`push_plans` places a short destination against the receive-pack advertisement
(`place_destination`: one remote match, `dst refspec X matches more than one`,
the source's `refs/heads/` or `refs/tags/`, else Git's eleven-line refusal and
its type-specific hint unless `advice.pushUnqualifiedRefname` is false), then
takes any leases and continues as `push_reported` did; `push_reported` wraps it
for full refspecs.

den#70: `explicit_fetch_command` serves `fetch [-q] [-f] REMOTE
REFSPEC...` for a configured remote. It lists the remote with `ls-refs`
(`listed`, shared with `ls-remote`), maps each refspec (`mapped_of`: full or
short sources, one-star globs, negative refspecs, `tag NAME`), fetches exactly
the mapped sources' objects (`fetch_names` over `fetch_selected`'s new `names`),
updates each destination with Git's fast-forward and tag rules
(`update_mapped`), applies the opportunistic remote-tracking update through the
default branch wildcard, follows tags as the configured fetch does, writes
FETCH_HEAD with every explicit entry for merge, and prints the report, unpadded
when it holds a rejection (`fetch_report_width`). `ls_remote_command` (den#68)
lists any transport's refs with Git's filters, tail-matched globs, peeled
lines, `--symref` and `--exit-code`.

den#63: `parse_index` reserves its lists to the object count, decodes
each name in its own region (`hex_name`) and merges `offset_order` without a
copy a pass, so a parse keeps one name and two ints an object.
`worktree.tree_id` and `flatten_tree` walk in a region and keep only their
result. `closure_received` queues received objects by rank with an int for the
type each link expects (`kind_code`), names them only when read
(`pack.received_rank_name`), and does each step in a region.

den#567 (a clone reads what it received once): a fetch keeps the temporary's
one descriptor from the first byte written to the last check. The scan takes the
file a 64 KiB window at a time; `pack.pending_projected` has `wiregit`'s
`project_received` read each object's links while its body is in hand
(`packcmd.links`, 21 bytes a link), and `check_closure` walks those, so no
object is inflated a second time to be walked. Links that do not parse are no
error until the walk reaches their object: it is then rebuilt
(`pack.pending_body`) and refused in the parser's words. An object the
repository held before is still read from there. The bodies of whole entries stay
in one window a kind for the deltas that follow; a base outside it is inflated
again. Only when the closure holds does `finish_pending` sync and hand over the
file, and `received_install` publish it: a fetch that is refused has published
nothing. A receive-pack still installs first. The tables of a received pack hold
small numbers as bytes, and sort and ordering scratch is given back.

den#63 (the checkout's reader): `object.reader_batch` opens one reader
for a batch that reads inside its own regions; `worktree.transition`,
`restore_paths` and `abort_merge` pass it to `install`, so a checkout parses
each pack index once. A session keeps each pack's bounds answer (`ends`) and
re-checks a read's pack with `rebound`: the size, header and trailer binding,
and the full `bounds` only when the size moved. An unopened session's
`session_peek` answers through `read_object`, so a reader whose packs cannot
open up front serves loose objects and fails a packed read as one read does.
`install` syncs neither the file it writes nor its directory (the pinned Git
syncs no worktree path); the pack, refs, index and configuration writers keep
theirs.

den#73 (the bounds at scale): `pack.NameSet` (`nameset`, `names_add`,
`names_meet`, `names_has`, `names_value`, `names_len`) holds object names and a type each by
open addressing on a name's leading 60 bits, as bytes and ints, so a walk adds
to it from inside its own regions. `wiregit.walk_plan(repo, roots, omit)`
walks a typed closure through one batch reader and returns a `Plan` (40 name
bytes, a type code, a size and a path's number an object; `plan_len`, `plan_name`,
`plan_into`), each step in its own region. It reads commits, trees and tags for
their links, and types a file from its storage (`object.named_kind`,
`pack.session_typed`) while `object.hold_packs` keeps the packs open;
`walk_checked` reads files too, for what came from elsewhere (den#532). `plan_more` adds the closure of more roots (include-tag's tags), and
`closure` keeps its names-list answer for its other callers.
`object.read_object`, `read_loaded` and `read_cached` open a loose file once: one
above 64 KiB goes in windows into the list they return (`loose_large`), and any
fault sends the read down the whole path, which names it (den#530).
`pack.session_cached_into` gives a caller's own list the only copy of a large packed
entry that is no delta (`plain_into`), with the entry looked up once; `unpack`
answers for everything else and names every fault (den#530).
`object.read_cached` and `pack.session_cached` read as `read_loaded` does but
rebuild delta bases through the session's `pack.Cache` (256 direct-mapped
slots by pack and offset, objects of at most 16 KiB, entered only once their
identity is checked). `pack.Writer` (`writer_begin`, `writer_add`,
`writer_finish`, `writer_discard`) writes a pack to an exclusive temporary one
object at a time: each tried against the last ten of its type below fifty
links, the shortest raw delta deflated and kept when smaller, the trailer
summed by reading the file back. An entry without a delta is written as it is
deflated (`zlib.deflating`, `deflate_step`: a block at a time, `deflate_with`'s
bytes), never held (den#530). `wiregit.write_plan` orders a plan as
`pack.encode` orders (type, then size descending) and writes it: first what
`pack.Copier` (`copy_begin`, `copy_more`, `copy_made`, `copy_end`) can take from
the local packs as it is stored, CRC compared and only a delta's base written
anew, then the rest through the writer, to which `copy_offer` and `writer_offer`
show the newest copied version of each path (den#532). `held_by(repo, roots, haves)` names what the other side has: it
walks commits from both ends to where they meet and opens only the trees there.
`upload` plans less that, from the client's haves, and sends the file in band-1
windows. Push plans with `pack_missing_observed`, less the same from the
advertised refs; it streams the file to a stream peer, and over HTTP
`transport.exchange_file` ends its one request with it (`http.Tail`).
Receive-pack finds
the pack's end with `pack.scan_begin`/`scan_more` (each entry inflated once)
and installs it through the streamed indexer (`receive_import`), falling back
to `import_pack` for a thin pack. `zlib.Tables`/`tables`/`deflate_with` keep deflate's match tables
across a writer's objects with deflate's bytes; `lengths` joins from two
queues; inflate holds the next bits and finds symbols in two-level tables
(`InflateTables`); `encode_delta` rolls its fingerprint between matches.

den#101 (one parse of each pack index a command): `repository.Repo`
carries `packs`, a `pack.Session` that is unloaded (`pack.unloaded`, no I/O)
until a command that reads objects opens it with `object.opened` (or
`worktree.opened` for a context): diff, log and show, blame, the status
family and commit do. `object.read_object` then answers through
`pack.session_find`, and `object.lookup` through `pack.session_prefix` (a
binary search of each loaded index); both answer exactly as `read_object` and
`prefix` do, because every other outcome takes that path itself: a read
through the session that fails for any reason (a pack replaced, truncated or
removed since it loaded), and any lookup while objects/pack lists other packs
than the session loaded. A load that fails leaves the session unloaded, so a
damaged pack's error is the per-read one. Readers made from an opened
repository (`reader`, `reader_open`, `reader_batch`) take its indexes with a
base cache of their own (`pack.with_cache`) instead of parsing them again;
`write_injected` checks for an existing object through the caller's
repository. The pack's structure and trailer binding are checked when the
session loads, once per pack per command. Object reads and lookups load an
index without its own trailing checksum (`load_read_index`), as Git reads one;
verify-pack, fsck, installation and housekeeping keep it (`load_index`). An
`Index` keeps the idx's name table as raw bytes (`names`); `name_hex` spells
one name, and `slot_named` searches the raw names.
`diff.collect` compares ids before it reads a body: endpoints are `Pending`
(a body to read from the object store by id, from the worktree, or a
gitlink's text), pairs with equal mode and id are dropped, and bodies are read
only for what remains (`bodies`, the 128 MiB aggregate bound over those).
The worktree side is `worktree.tracked`: a regular file or symbolic link whose
lstat is stat-clean against its entry (status's `stat_clean`: the times by
whole seconds, as Git compares them, and the racy rule through the index
file's mtime second) takes the entry's id unread; any other is hashed as it
streams. Ancestors are checked once per directory across the sorted walk
(`parents_verified`). A cached diff against HEAD reads HEAD's tree as status
does (`worktree.head_tree`: the index's own entries when its cache tree's root
names HEAD's tree) unless an entry is unmerged or intent-to-add. The
autoRefreshIndex step (`refresh_known`) answers each entry from collect's hash
when the locked index still holds the entry collect compared, and otherwise
as `refresh` did, skipping a stat-clean entry, so no file is read twice.
When collect found every entry stat-clean and hashed none
(`Collected.stat_clean`, counted by `pending_worktree`), `diff.dispatch` does
not call it: no index lock, no second parse of the index, no second lstat of
each entry. A diff of the worktree against the index starts from an unopened
context; `collect_known` opens the packs (`worktree.opened`) only when a
differing body is read from them (`known_bodies`). `repository.read_bytes`
takes a file of 64 KiB or less in one read and keeps that chunk as its answer;
a larger file is read in 64 KiB chunks into one buffer of its size, since the
runtime hands back a copy of each chunk it builds and one read would hold a
large file twice.

`pack.session_kind(s, name)` and `object.kind_cached(r, id)` answer an
object's type without rebuilding it: a packed object's from its entry header,
a delta's from its base's header in turn, with a read's header, size and
delta-base checks and no inflate, CRC or identity hash; a loose object is read
whole. `closure_received` types so each object the repository held before a
fetch; what the fetch received is read and checked as before. Neither loads a
session: through an unopened one a packed object is read whole, as
`session_cached` and `session_peek` answer, so a caller may type objects inside
its own region. `closure_received` opens its reader's packs once, before the
walk's per-step regions.

den#72: `clone_name` derives a clone's directory from its URL when none
is given; `clone_mode` fills an existing empty destination and empties it again
on failure, and reports an empty repository for Git's warning. A local clone's
source is found as `PATH/.git`, `PATH`, then `PATH.git`, and an unborn HEAD is
named only when the source's `lsrefs.unborn` would advertise it.

Pull reads CLI/config rebase and ff policy, performs the configured fetch and
reuses the existing merge/replay engines, including their conflicts and named
limits. Explicit --rebase/--no-rebase overrides configured pull.ff=only; explicit
--ff-only still wins. Unconfigured divergence and ff-only divergence fail before
ORIG_HEAD publication. Rewritten-upstream/fork-point rebase, octopus/refspec
selection and existing unconfigured local-path transport remain named limits.
There are 48 remote/tracking, 48 configured/lease/failure and 26 pull groups beside
the typed matrix: 892 portable groups per tier, including the one reviewed
service-output difference below. Units and review-binding mutations are separate.
This is not an M5 completion claim; additional configuration forms, protocol v0/v1
and general failure-output parity remain separate. Smart HTTP (den#65) is below.

### SSH protocol boundary

An ordinary sshd that does not accept GIT_PROTOCOL serves protocol v0. Den does
not speak protocol v0/v1; those remain later transport work. The local SSH
fixture endpoint selects explicit upload/receive service paths under its owned
fixture directory. Those wrappers export GIT_PROTOCOL=version=2 and exec the
pinned services. They do not change sshd or SSH configuration, install keys, or
provide a protocol fallback.

The fixture installer accepts `--lane` (an owner directory name, with a legacy
default). Its root guard checks the declared owner and resolves symlinks before
writing; mismatches and path escapes fail by name. Default fixture
config/service bytes are regression tested, and scope units use synthetic homes
confined to their own checkout. The installer takes its reservation lock prefix
from `DEN_SSH_CORE_LOCK` (absolute; the lock is `<prefix>-<slot>.lock`) and
refuses without it. The live client checks its host and fixture root against
the plan (`DEN_SSH_HOST`, `DEN_SSH_PEER_ROOT`) before any network access: both
must be set, the host must equal the planned host, and the root must be
normalized, inside an owner directory and equal to the planned root. There is
no default host or root; `tools/gate-record` does not run the SSH leaf without
both.

System SSH starts with an argv vector. The remote command's program word goes
bare when it is plain (letters, digits and `._/+-`), as the pinned Git sends it
(measured with a recording ssh), and is quoted as a literal executable otherwise;
the path is always single-quoted. A POSIX shell gives the far side the same argv
either way (`tools/ssh-argv-test.py`); GitHub's ssh service refuses the quoted form. URI/scp-like paths, user/port parsing and pre-exec option
injection/control validation share one transport boundary. IPv6 and encoded SSH
URLs remain named limits. Twelve live Mac-to-peer groups cover clone, normal
checkout, space/quote/shell-literal paths, incremental fetch, push, stale/matching
leases and v0 refusal. Canonical objects are independently checked against the
pinned server; Mac Git is not the oracle. CLI/config service selections are literal
executables, never an added command-language parser.

### Named receive-service diagnostic limit

`wire-push-service-stderr` / `lease-delete-match`: both clients reject deletion of
the system service's current branch with status 1, the same per-ref status report
and identical complete local/remote state. Git renders the service diagnostics
with `remote: ` and side-band-64k display padding; den forwards the same service
text directly. Negotiated push side-band-64k progress rendering remains separate.
`tests/review/vc16-push-service-stderr.json` binds this one reviewed non-parity row
to its exact argv, environment, stdin, input file bytes/modes, both complete
outputs/statuses and both complete resulting states. The row fails if either
side or its inputs change; it is reported as REVIEW, never an exact parity pass.
Raw processes and states remain under `target/runs/wire-configured-*/`.

### Named auto-identity limit

`wire-remote-auto-identity`: the no-override fixture has a visible HOME directory
and readable GIT_CONFIG_GLOBAL file. Git's `config --show-origin` sees the fixed
name/email from that file immediately before and after `remote rename` in the
same fixture environment. Nevertheless, the appended rename reflog line uses the
OS-derived identity rather than those configured values. This is a bounded
observation of the pinned binary, not an assertion about every Git environment.
The original process/state captures are retained in
`tests/review/vc16-remote-auto-identity.json`; the dedicated reproduction keeps
visibility checks, raw argv/environment/results, global file bytes and both
reflogs in `target/runs/wire-remote-identity/{captures,summary}.json`.
Den uses its shared configured identity boundary. Exact tracking rows therefore
pin GIT_AUTHOR_NAME/EMAIL and GIT_COMMITTER_NAME/EMAIL beside the fixed dates;
auto-identity mode remains a named non-parity limit. No hostname is synthesized.

## Smart HTTP transport (den#65)

| Module | Owns |
|---|---|
| `src/http/url.lu` | RFC 3986 `http`/`https` origins: host, port, path; refuses userinfo, queries, fragments, bad escapes and control bytes without echoing them; plain `http` only for literal loopback |
| `src/http/framing.lu` | RFC 9112 response heads (status line, fields, obs-fold unfolding, Content-Length and chunked framing, chunk sizes and extensions), each bound named |
| `src/http/client.lu` | one owned connection: request writing, response reading, persistent connections, informational responses, trailers, the single Basic challenge retry, one new connection when a kept one ended before a read's answer began; one long-lived read buffer refilled per read |
| `src/http/tls.lu` | the standard library's TLS 1.3 client: roots from `--tls-roots`/`DEN_TLS_ROOTS`, `/dev/urandom` entropy, the UTC clock; each record read in its own region |
| `src/http/auth.lu` | Basic credentials from `DEN_HTTP_USER`/`DEN_HTTP_TOKEN` or a no-echo prompt; diagnostic redaction |
| `src/http/redirect.lu` | initial same-scheme discovery redirects, at most five, rebased on the discovery suffix |
| `src/transport/peer.lu` | one peer type over a stream channel or an HTTP connection; discovery envelopes (direct v2 or the matching banner, flush and v2), RPC status and content types |
| `src/transport/http_sideband.lu` | receive-pack side-band-64k demultiplexing for HTTP push |
| `src/wiregit/http_options.lu` | `--tls-roots=PATH` for one command |

Fetch and push share every wire, pack, closure, lease, status-report and
ref-publication path with the stream transports; HTTP only changes how a
request and its response travel. A response is received whole, within the
caller's cap, before the existing parsers see it. Push sends commands and
pack in one POST and is never retried. Every read appends to the connection's
one buffer inside a scratch region (wolf's `[mem.region.outer-write]`): a
replaced buffer, and the TLS client's per-record temporaries, would otherwise
live until the connection ends. Measured on one 32,000,000-byte body, peak RSS
went from 5.1x the body (plain) and 65.5x (TLS) to 3.1x and 3.3x.

The rows are `tools/check-http`'s, listed with den#65. Fixture PKI, keys included, lives under `target/pki/<row>` and is removed when the row ends, never under the uploaded `target/runs`; `tools/evidence-modes.py`, last in both gates, refuses an upload path a non-owner cannot read or that holds a private key. The live rows reach
github.com only; their SKIP is by name when github.com:443 does not connect or
when no distribution root bundle exists, and the push row's also when
`DEN_LIVE_HTTPS_URL` and `DEN_LIVE_HTTPS_TOKEN` are not both set. A SKIP is not
a pass.

Limits by name: close-delimited HTTPS bodies (wolf-std#133); credential
helpers; `http.*` configuration other than `http.followRedirects=initial`;
cookies, proxies, content codings, HTTP/2 and protocol upgrade; protocol v0/v1
advertisements; RPC redirects; side-band push messages over ssh and `git://`
(den#60's). A fetch response streams with no whole-body cap, so den clones its
own repository, a pack over 300 MB; the live row compares it with Git's clone
(den#61).

## Submodules (den#77)

| Module | Owns |
|---|---|
| `src/gitmodules/gitmodules.lu` | `.gitmodules` parsing in file order: per-key warnings for suspicious names (a `..` component), dash paths and URLs and invalid `ignore`; fatal invalid `update`, `fetchRecurseSubmodules` and `shallow` values |
| `src/gitmodules/url.lu` | relative URL resolution against the superproject's remote, `url.<base>.insteadOf` and `pushInsteadOf` (longest prefix; the stored URL stays the original) |
| `src/gitmodules/layout.lu` | `.git/modules/<name>` at any depth, the worktree's `gitdir:` file and the relative `core.worktree` |
| `src/worktree/submodule.lu` | a submodule worktree's state (populated, HEAD, modified, untracked) from its own scan, rolled up through nested submodules, and the `ignore` setting in force |
| `src/diff/submodule.lu` | `--submodule=log` summaries and `--submodule=diff` bodies from the submodule's own repository |
| `src/plumbing/ls.lu` | bounded `ls-tree` and `ls-files` |
| `src/submodule/` | `submodule status`, `init`, `update`, `sync`, `foreach` and `clone --recurse-submodules`; `active` as gitsubmodules(7) defines it; the internal describe `status` prints |
| `src/wiregit/url.lu` | the protocol policy (`protocol.allow`, `protocol.<name>.allow`, `GIT_PROTOCOL_FROM_USER`) and rewriting for every transport |

A gitlink is one index entry and one status row; the scan never descends into
it. Its state comes from a scan run inside the submodule's worktree, and its
pseudo-blob (`Subproject commit <id>`, `-dirty` for modified content) is what
diff and commit summaries see. `update` clones every submodule first, with one
retry pass, then checks each out detached at its gitlink; a clone run for a
submodule passes `GIT_PROTOCOL_FROM_USER=0`, so `file://` is refused unless the
policy is `always`. A gitlink's index entry keeps its directory's stat from
when the superproject's checkout made it, as Git's does; the rows' index proof
allows exactly that for mode-160000 entries.

The rows are `tools/submodule-test.py`'s families (read, status, diff, clone,
hostile, transport, work, refusals) through `tools/check-submodule`, listed in
den#77. Limits by name are in the README's Submodules section.

## Embedded repositories

An untracked worktree with its own valid `.git` directory or gitfile is an
opaque directory. Status renders one `path/` entry even with `-uall`, and
normal grouping may fold it into an untracked parent directory. Directory
ignore rules apply before recognition. An empty `.git` directory is not a
repository: its metadata is skipped and ordinary sibling files are scanned.
The outer scan never reads embedded worktree contents or resolves its HEAD.

`repository.embedded(path)` recognizes the repository layout without opening
its configuration; an unsupported inner format therefore remains opaque to
status. `FileState {kind: 1, mode: 0}` is the untracked-directory sentinel,
not a gitlink and never a blob. Status alone appends its trailing slash. Add
resolves all selected embedded HEADs before writing anything, converts each
to mode 160000 and reuses the existing gitlink writer. A child-only pathspec
inside an untracked repository is a successful no-op, unless an ignored
parent requires the ignored-path error; once a gitlink is tracked, the
existing named child-pathspec error applies. Linked-worktree
stores and unsupported inner formats retain their named add refusals.

Opaque scanning does not waive transition safety. Before a safe switch or
merge writes anything, the shared collision check probes a proposed target
by name when it lies below an opaque directory. Existing files still cause
Git's untracked-file refusal. Branch checkout/switch, fast-forward merge,
configured fast-forward pull and stash apply share this protection. The
explicitly destructive hard-reset and source-restore paths retain Git's
matching overwrite behavior; they are not turned into den-only refusals.

Two named divergences are bound in `tests/review/embedded.json` and exercised
by `tools/embedded-test.py` through `check-worktree`:

- `embedded-repository-advice`: one plain warning per new gitlink replaces
  Git's warning and multi-line hint block. Exact command/stdout/stderr/status
  bindings cover ten fixed rows; all resulting files are compared separately.
- `unborn-add-preflight`: adding an unborn repository fails with Git's error
  bytes and exit 128, but leaves the entire outer repository unchanged. Git's
  bulk add may already have written the changed tracked file's loose blob;
  the two fixed rows bind that exact extra object. Neither side publishes an
  index or HEAD change, and neither changes the embedded repository.

Complete captures retain process bytes and every file's bytes/mode. Resulting
state comparison permits only the existing loose-compression rule and six
index words independently proved against each tool's own lstat. Existing
tracked-gitlink limits remain: porcelain v2 status, submodule move and
worktree restore are named refusals, not parity rows. This does not implement
`submodule add`, `.gitmodules` authoring or repository absorption.

Sources: gitrepository-layout(5), DESCRIPTION, HEAD, objects, refs, commondir;
git-status(1), Untracked files and porcelain output; git-add(1), embedded
repositories; gitignore(5), directory patterns. Behavior was measured against
the pinned Git executable without consulting implementation source.

## Pack writing and inspection (den#34)

`pack.encode_delta(before, after)` is the diff work's original matcher extracted unchanged
from `diffbinary`; both binary patches and pack construction call this one
encoder. It returns owned instruction bytes with `DeltaErrors = {invalid, limit}`
and a 16-MiB input cap. The existing `apply_delta` independently decodes them.

`pack.encode(bodies: List[Body], mode)` returns owned `Encoded {data, index, name}`.
Modes are `none`, `ofs` and `ref`; construction hashes canonical objects,
deduplicates identities, orders by type and descending body size, tries the
previous ten compatible entries and never exceeds fifty delta links. Selection
compares the complete compressed entry cost, including the reference. Bounds
are 10,000 input objects, 16 MiB per body and 128 MiB aggregate input/output.
These are charged payload bounds, not peak RSS or a streaming writer promise.
The generated idx-v2 uses 31-bit offsets because the output cap is below 2 GiB;
the existing reader still accepts independently tested 64-bit offset tables.
Beyond that encoder budget the CLI uses `pack.file_begin`, `file_reuse`,
`file_add` and `file_install`. Only the index columns and a bounded delta window
are retained by that writer. It produces large-offset slots when necessary.
It validates the pair and follows the same publication order as `install`.

`pack.install(gitdir, encoded)` writes an exclusive temporary pack/idx pair in
`objects/pack`, syncs both, and validates every object through the pack-reading work's unchanged
reader before renaming pack then idx and syncing the directory. Existing pairs
are verified rather than overwritten. `install_injected` exposes explicit
write/sync/rename/directory-sync failures for tests, never an environment switch.
Ordinary prepublication errors remove owned temporaries; an idx-rename error
also removes the newly published pack. Abrupt termination can leave an orphan
pack; this is not a two-file atomic transaction. Neither construction nor
publication removes loose objects. Repeated publication can repair a missing idx
only after validating the existing pack against the new idx. Housekeeping is below.

`pack.inspect(idx_path)` returns physical-order
`PackedEntry {name, kind, size, stored, offset, depth, base}` records in
`Inspection.objects`, with the pack's logical size in `bytes`. Its
`entry_read`, `entry_reserved` and `entry_window` counters describe entry
reconstruction work, excluding index/checksum I/O; they are not RSS.
Cumulative work counters saturate at the native integer maximum. Inspection's
first read of each entry is 128 bytes (`inspection_cache`); ordinary reads keep
4 KiB. The stream is then read from the entry's start in the same windows, so
refusals and CRC checks are unchanged. For deltas,
`size` is the instruction-stream size, not the reconstructed body size; `stored`
includes the header/reference/zlib bytes. `paths` and `names` provide validated
pack inventories. All checksums, CRCs, delta application and canonical identities
remain checked by the existing reader, even when loose copies exist.

`pack.inspect_projected` gives `fsck` the verified members while their bodies
are live. `pack.Members` assigns slots by full 20-byte object name, even
when a forward link introduces a target before its owner. Links use a slot
number and type byte, with one range per source rather than repeated names.
The projection keeps identity diagnostics and commit dates, not the payload. Loose names and earlier packs determine which copy
supplies those facts. All physical copies still get strict checks. Index order
selects the semantic error; physical order determines identity output. A later
inventory error still precedes an earlier member error. Damaged packs keep the
same offset-order diagnostic scan. `tools/fsck-pack-work.py` counts opens on
the release and checks a separate build's physical offsets and parser calls.

`packcmd` implements stdin object lists to `pack-objects` with the repository's
`objects/pack/pack` output base; `--delta-base-offset`, zero/default window/depth
and quiet/no-reuse forms; `verify-pack` and its exact verbose listing/histogram;
and `count-objects [-v]`, using actual allocated blocks from full stat word 8.
That word is in 512-byte blocks; display converts the summed value to KiB.
Counting uses fixed index metadata and file stats, not a retained object-name
inventory or a scan of pack payloads. Missing allocation metadata refuses by name.

`pack.index_count(path) -> int ! PackErrors` performs the ordinary structural
index checks and returns the count without reading names or hashing payloads.
`session_holds` and `session_contains` return `bool ! PackErrors`: I/O errors
are never absence. Both return false for an unloaded session rather than
loading descriptors inside a caller's scratch region. `session_contains`
mutably reuses the command's bounded index windows. The writer gate compares valid packs, canonical
object bytes and sizes, never pack-byte identity or pack-hash stdout parity.

Bounded `fsck [--full] [--no-dangling] [--no-reflogs] [--no-progress]` validates
all loose/packed objects, parsed trees/headers/identities, typed graph links,
HEAD/refs/index/reflog roots and dangling tips. All links mark their target as
used, even in unreachable subgraphs. When the inventory contains missing edges,
a separate walk from the roots reports the first broken link to each reachable
missing target. An index root already reported as missing has no source link.
Den orders broken links by target name, then dangling and missing records by
object name. `tools/fsck-tips.py` compares complete Git records in that order,
including both lines of each broken link, without deduplicating them. Standard
error, exit and repository state are compared directly. Single-file commit-graph
validation and bounded missing/corrupt/type/root diagnostics are described
below. Unmeasured diagnostic combinations, split/Bloom graphs, strict/configured fsck
and alternate stores remain named. The main packed fsck and count-objects rows
both require parity. Bitmaps, multi-pack-index, cruft packs,
.keep policy and pack-objects thin/stdout or nondefault window/depth forms remain named.

The writer gate uses 61 source fixtures (16 original, similarity, den-origin,
34 packed (den#26), six stash/notes (den#32) and three larger repetitive/binary/mixed (den#37)
sets), each in none/OFS/REF modes. Per native
and release tier it validates 15,207 objects across 183 pairs. Complete process
captures retain both tools' states; command and refusal counts are derived from
the final captures rather than conflated with object comparisons. Maximum
measured OFS/Git is 1.025967 and REF/Git 1.399425, below 1.5; REF has narrow
headroom. No-delta mode is also gated at 1.5 against Git explicitly given
`--window=0 --no-reuse-object` (maximum 1.054644). Its similarity/default-Git ratio
12.254789 remains separately recorded, not hidden by the matched-mode baseline. Independent publication/corruption tests and a real
fifty-link chain complement bounded actual-checked delta units. Component counts
are separate from the inherited gauntlet's counts.

## Housekeeping and validator (den#37)

`packcmd.reachable(repo)` returns an owned typed closure from refs, HEAD, reflogs
and index entries/cache trees. It reuses the existing tree/header/ref/index/reflog
parsers, never `index.write_tree`. It interns each queued name and checks
each edge's expected type without keeping duplicate links. It retains no object
payload between visits. The 512 MiB reader guard and separate limits of the
ref, index and reflog root readers still apply.
`index.cached_trees` exposes valid OIDs through the existing TREE parser.

`packcmd.repack(repo, keep, remove, fail)` separates selection, `pack.encode_with`,
verified `pack.install` and retirement. `pack.reuse_plan` chooses at most one
stored entry per selected name across all source packs, leaving loose objects
and uncopyable chains to the encoder. `pack.reuse_copy` checks source CRCs and
rewrites OFS distances using the chosen base's new offset. The housekeeping
probe's `reuse-census` reports the number of entries that ran through the
encoder, independently of the stored-byte comparisons.
The CLI accepts `repack -a -n -q`,
optionally `-d`, and `-k` with `-d`. Without `-k`, an unreachable old packed
object causes a prepublication refusal: retirement never discards a unique body.
`-k` keeps all old loose and packed identities. The synced
`objects/info/den-repack-retire` record identifies a replacement and old pairs;
`recover_repack` revalidates the replacement and old index bindings before every
removal. Only an empty old index may be retired without a replacement. Failure
seams cover publication, the retirement record and the pack-before-idx removal
window. Missing old companions can temporarily block ordinary den lookups;
recovery precedes the next repack inventory. No multi-file atomicity is claimed.

`packcmd.prune_packed(repo, dry)` validates every packed copy, checks each object
again before loose removal, then removes empty fanout directories. Dry-run output
uses ascending prefixes and raw within-directory order. Its differential runs
both tools on one immutable physical fixture, preserving exact output rather
than sorting it. GC expiry, reflog expiry, ref-packing, server-info publication,
incremental repack, `-A`, .keep/cruft/bitmap/multi-pack-index and transport policy
remain named; repack does not pretend to implement gc. Foreign temporaries and
incomplete retirement records are preserved, never swept.

`packcmd.parse_commit_graph(bytes)` is a pure bounded parser returning owned
`CommitGraph`/`GraphNode` metadata. The 16-MiB single-file format
checks header, nonoverlapping chunks, OID fanout/order, parent/EDGE positions,
generation-v2 overflow slots and checksum. A parsed graph is not a clean verdict:
fsck also compares trees, ordered parents and timestamps with canonical commits
and checks generation ordering. `GraphDiagnostic` carries measured corruption
text; `Unsupported` names unmeasured forms. Split/Bloom/unknown chunks refuse.
The node count is bounded by the OID and commit data chunks, and each extra
parent must fit inside the EDGE chunk. `tools/fsck-commit-graph-limits.py`
checks the parser separately from the command. `tools/fsck-graph-limits.py`
covers the object and link counts, late diagnostics and both 50,000-path histories.
These changes do not remove limits from repack, ref listing or the index reader.
Object diagnostics retain exit-bit distinctions for missing links, corrupt loose
objects, wrong tree types and ref/HEAD/cache-tree errors; complex ordering stays
named. No new production dependency or second delta encoder was added.

`tools/check-housekeeping` runs 56 exact housekeeping rows plus four separately
named unreachable-retirement refusals, 41 exact immutable fsck rows, three graph
metadata clients, closure and recovery clients, and six actual-checked parser
groups per native/release tier. Full captures include every file and mode.
Housekeeping compares canonical objects, per-pack membership and validated pairs
under R4c; compressed loose bytes compare by raw bytes and oid with
interoperable compression, and optional reverse-index
representation is retained in captures rather than treated as pack-byte parity.
All nonrepresentation paths remain exact. M4 is not complete.

## Blame attribution (den#30)

`blamerange.selection(count, ranges, raw_path)` is pure numeric range syntax;
regex/function ranges are named refusals. `difftext.comparison` supplies the
whitespace comparison policy, and `correspondence` returns owned
`LineLink {old_line, new_line}` records through the existing Myers/compact
boundary. Changed repetitions/hash collisions and reordered common lines refuse
before matching; unchanged repeated content maps directly. Each edit search's
scratch is reclaimed. Ordinary comparison retains final-LF identity; `-w`
normalizes ASCII whitespace while preserving one physical line boundary.

`blame.attribute(repo, evaluated_commit, raw_path, options)` returns owned
`Result {data, path, sources, rows}`. Each `Row {source, original}` uses zero-based
coordinates into `Source {value: walk.Commit, path, previous}`. `Previous` is an
empty/single list, never a fabricated parent. Identical whole-file parents take
priority; otherwise raw parent order controls transfers. Missing paths follow
whole-file rename pairs from the existing diff collector/pairer, not `-M`/`-C`
line-movement heuristics. Commit/blob/rename-input payload and line-position
charges cap at 128 MiB, work items at 10,000, bodies at 16 MiB;
these are operation/payload bounds, not a streaming or peak-RSS guarantee.

`blame.render(context, result, options)` validates public result indices and
renders default columns or porcelain/line-porcelain bytes without publication.
It reuses unique abbreviation, date and path-quoting boundaries, reclaims each
line's scratch and caps output at 128 MiB. Paths/content/porcelain identities
remain raw bytes. Multiple origin paths for one commit and unsupported metadata
or display widths refuse explicitly. The CLI resolves one revision through
`revsyntax`/`revision`; clean default worktree contents are checked against HEAD.
Uncommitted content, revision sets, regex/function ranges, all move/copy levels,
ignored revisions, reverse history, alternate contents, nonregular paths,
mailmaps, attributes, transcoding and unsupported configuration stay named.

`tools/check-blame` requires native/release exact output/status and complete
immutable state over 241 new and 50 original-corpus rows **per loose/packed mode**.
Six importing-client rows per mode include raw non-UTF-8 paths, returned ownership,
exact/over/invalid payload caps and malformed public results. Ten named scope
rows per mode are separate non-parity captures. A bounded actual-checked program
covers ranges and shared correspondence. No index/object/ref/reflog is written.
Pack housekeeping and inherited M2/M3 boundaries remain open.

## Stash and notes (den#32)

`stashlog` and `notestree` are pure layers with an actual-checked program.
`stashlog.Record {before, after, rest}` owns one stored reflog record;
`parse(bytes)` refuses malformed or unterminated records by name, `without(list,
n)` is the measured drop rewrite (the following record takes the removed one's
old id), `line`, `message` and `render` produce stored and `stash list` bytes.
`notestree.Note {object, blob}` sets stay sorted by object hex; `insert`,
`find`, `with_note`, `fanout` (flat until all sixteen first-hex-digit
groups hold two notes, two-hex directories after, more than sixteen notes in
one directory refuses) and `display` (the measured history block) are pure.

`stash.construct(ctx, snapshot, message)` builds I and W from a caller's scan
and writes objects only; `stash.changed(snapshot)` decides "No local changes".
W records the worktree of every path tracked by the index or HEAD. `publish`
compare-and-swaps `refs/stash` with an always-written reflog whose message is
W's message with whitespace collapsed by the shared reflog writer. The command
edge refreshes and writes the index first, then constructs, publishes and
resets through `worktree.transition` (keep-index: `mixed` to I plus
`restore_paths`), ORIG_HEAD and `commit.publish_ref`'s same-OID HEAD record.
`stash.apply(ctx, stash, name)` is recovery: it reads only stash-like (two
parent) commits, merges W into the current index tree with `mergetree.plan`
(the trivial base-equals-ours case takes W directly, so whole-tree renames
need no rename topology), refuses unattributed content conflicts before writing
(an attributed conflict records its stages and exits 1), checks safety with
`worktree.merge_check`, writes the index tree, merged tree and AUTO_MERGE, then
`transition(..., "merge")` and resets changed paths to their previous index
entries as zero-stat tree entries; new paths stay staged with fresh stat.
`records`, `drop` (reflog lock first; a kept value still written loose) and
`clear` own the durable list. Operands go through `revsyntax`/`revision`:
none is `refs/stash@{0}`, a bare integer N is `refs/stash@{N}`.

`notes.read(repo, ref)` accepts any permitted fan-out and refuses other tree
entries by name; `write_tree` writes the measured shape through the raw tree
writer; `display` renders a note for history. The command edge implements
`add`/`show`/`list`/`remove`/`get-ref` for `refs/notes/commits`; history now
displays the default ref in the default format and refuses other refs,
formats and patch-with-stat by name. `tools/check-stash` requires native and
release exact complete state for 104 cases (395 processes) and 39 named
refusals per loose/packed mode, the independent `probes/stash-client` (19 rows
per mode, including `construct` naming the oracle's `stash create` commit with
only new objects written), and the bounded checked program.

## Surfaces

The original surface census was measured on wolf 0.2.35 (`cf0c13d3`), bundled
std `2386522e`, Ubuntu 24.04 on a Linux x86-64 host's CPUs 12–15. M1/M2 implementation
measurements use another Linux x86-64 host's CPUs 0–5; diff uses CPUs 6–11 with the same pinned toolchain/container. “Checked” below means the observation's
`verdict` from `wolf conform-run --checked --json`, never its process status
(which is 0 even for a static rejection). Full logs are kept in the history at
commit 3281f37.

| Need | Exact surface; measured verdict | Witness / disposition |
|---|---|---|
| SHA-1 / SHA-256 | `hash.new1/update1/final1/sum1`, SHA-1 rounds from boreutils; `std.x.crypto.sha2.sum256`, exposed as `hash.sum256` | `hash`, `src/hash_test.lu`: empty, abc and 56-byte standard answers plus five streaming splits on native + checked; SHA-1 provenance corrected (below) |
| zlib inflate/deflate | `src/zlib`: original RFC 1950/1951 codec, levels 0/1/-1 | Four checked programs pass; native/release independent zlib and Git interop. No `std.compress` dependency or FFI |
| Files / metadata | `fs_fstat_record` returns all 20 words, with `have=1048575` here. ctime_s/ns [16/17], mtime_s/ns [14/15], dev [9], ino [10], mode [4], uid [6], gid [7], size [1] | `stat`: native + checked. mtime exactly 1700000001.987654321; size 6. Mode is permission bits only: construct Git's type bits from kind. Index words truncate to 32 bits, without a trapping signed cast |
| File operations | `std.fs.create_new_with_mode`, `move_file`, `sync`, `sync_dir`, `symlink`, `read_link`, `lstat`, `realpath`, `entries`; builtin `fs_lock/unlock` | `files`: native + checked, exclusive creation, sync/rename, lock/unlock and symlink round trip. Unix advisory locks are not Git's `.lock`-file protocol; use exclusive create for that |
| Write-only non-truncating open | Absent: modes 0/5 read only, 1 truncates, 2 appends, 3 reads+writes, 4 exclusive-create; 6/7 invalid | `open`: native + checked. Existing wolf-lang#908 covers the missing non-creating writable modes; #684 is st_blksize and #706 is rename-no-replace, not this API. Do not describe mode 3 as write-only. No new duplicate issue proposed |
| Non-UTF-8 paths | `std.fs.entries`/read_link preserve bytes, but path arguments are `str`; `str_from_utf8([255])` raises utf8 | `paths`: native + checked. wolf-lang#687/#912. Partial surface, not a byte-path API; unsupported input remains named, never silently transcoded |
| Processes / pipes | `os_pipe`, `os_spawn_fds`, `os_wait`; std.process's pipe, set_stdin/set_stdout/start/wait wrappers | `process`: native + checked, bytes “both ways”, wait 7; no host process targeted. Spawn helper is lane-owned shell text |
| TCP | `std.net.connect/listen_with/port/accept/read_bytes/write_bytes/set_deadline/close` (`listen` is the simple wrapper) | `tcp`: native + checked, loopback ephemeral port, binary 00 ff 0a round trip in both directions |
| TLS | `std.x.tls.client.begin/complete/read/write/close`, explicit concatenated DER roots and caller entropy; TLS 1.3 ChaCha20/X25519 profile | `tls`: native local OpenSSL handshake + 3,853 application bytes; GitHub:443 returns unsupported_alg with system roots. Actual checked verdict is unsupported (step budget exhausted during mem), not a handshake. No blanket “TLS absent” claim. den#65, std `d4a4d4c`: RSA, RSA-PSS and P-256/P-384 chains validate to a supplied root set, and github.com:443 completes with a distribution's roots |
| Dates | `std.time.local`, `std.time.format` (both files are one module), format `%a %b %e %H:%M:%S %Y %z` | `time`: native + checked: Tue Nov 14 22:13:20 2023 +0000. Offset is explicit; zone names not inferred |
| Terminal / pager | `os_isatty`, `std.term.group`; term mode/size APIs exist | `term`: native + checked under redirected streams; pinned pager is cat, colour off. No interactive TTY session claimed |
| Regex | No `std.regex` | `regex`: E0301 native + checked; existing wolf-std#99. Vendor scent only when log --grep/-G needs it |
| Globs | No `std.glob` | `glob`: E0301 native + checked; implement Git ignore/pathspec grammar in den, not a new generic dependency |
| Big integers | No `std.bigint`; not needed by den | `bigint`: E0301 native + checked, existing wolf-std#100 |
| Large packs / memory | `fs_read_at`, `fs_seek`, per-window region reclamation; no `fs_mmap` builtin | `read-at`: native + checked scan 100,000,000-byte sparse file in 64-KiB windows. Native repeated reads after warm-up: 8,339,710 and 8,495,314 ns, median 8,417,512 ns; RSS 2,588–2,652 KiB (`gauntlet-8.log`). Sparse, warm-page-cache read, not a disk benchmark. `mmap`: E0301 on both. Use a bounded window cache, not whole-pack reads |
| argv[0] | `env_arg0() -> str` since 0.2.36 (wolf-lang#904); 0.2.35 had none | `argv0`: E0301 at 0.2.35. At 0.2.36 it resolves; the old probe's `env_arg0() else …` met E0608 (`else` needs a fallible operand) on native and checked, so the probe prints `env_arg0()` and is expected present. The git alias by argv[0] is den code, still to come |
| C ABI / muzzle | No dependency: den is a hosted/static wolf executable over wolf-std | `muzzle` probe; README and LEDGER read. A future C-facing libden needs the C ABI membrane and an explicit allocator/ownership convention (malloc/free for caller-owned results), not muzzle as a VCS dependency |

No stat nanosecond gap was found; the prediction was wrong. std.fs.fstat is
only the older three-field wrapper; using its name instead of the full
builtin would throw away available information. The table deliberately
separates standard-library wrappers from language builtins.

### Gaps to send upstream (not filed from here)

- wolf-std (resolved by its public-PKI client at `d4a4d4c`, pinned in den#65): the TLS client could not complete the observed GitHub chain;
  `tls-github-native.log` returns `complete=unsupported_alg`, with explicit
  system roots. The deterministic local RSA-signed certificate reproduces
  `complete=unsupported_alg` (`tls-local-rsa-native.log`); an Ed25519 local
  certificate succeeds against the same native client. Existing tests cover the
  narrower supported profile; HTTPS remains deferred, not absent forever.
- wolf-lang: compiling the TLS probe for the actual checked machine exhausts
  the mem-phase step budget before any handshake; both local and GitHub
  checked logs witness this. Consider a way to set the budget for this
  library-sized program; do not substitute `wolf run --checked` (native).
- Existing gaps remain #908 (open), #706 (rename-no-replace), #684 (st_blksize; not needed by index v2), #687/#912 (paths),
  wolf-std#99 (regex), #100 (big integers). zlib and Git globs are den work,
  not requests for unrelated standard-library features.

## Zlib component boundary

Implemented in `src/zlib/{inflate,deflate,huffman}.lu`. Public API:

```wolf
pub error InflateErrors = {truncated, bad_header, dictionary, checksum, invalid, limit}
pub error DeflateErrors = {invalid, unsupported_level, limit}
pub struct Inflated { data: List[byte], consumed: int }
pub fn inflate(src: List[byte], max_output: int) -> Inflated ! InflateErrors
pub fn inflate_raw(src: List[byte], max_output: int) -> Inflated ! InflateErrors
pub fn deflate(src: List[byte], level: int, max_output: int) -> List[byte] ! DeflateErrors
pub fn deflate_raw(src: List[byte], level: int, max_output: int) -> List[byte] ! DeflateErrors
pub fn adler32(src: List[byte]) -> int
```

The encoder's three-tag row has a public name to satisfy W0602 at the pinned
compiler; its set is unchanged from the adopted API. Limits are inclusive
(adopted): output exactly at the cap succeeds; another byte
is `limit`; a negative cap is `invalid`. Input is read-only, output owns its
storage, and no source list is retained. `consumed` counts bytes, including
partial final-byte padding and, for `inflate`, the framing/checksum. Raw
inflate excludes framing. A caller advances by consumed, never by output size.

Inflate validates CM=8, CINFO<=7, FCHECK, FDICT and Adler; distance is bounded
by the advertised window. Stored/fixed/dynamic blocks share prior history.
Tree space accounting rejects oversubscription and incomplete trees except
the RFC's one-bit single data symbol and empty distance alphabet. Empty
distance codes cannot be used for matches. All source bounds are checked.

Level 0 uses stored blocks. -1/1 uses a 32-KiB window, hash chains capped at
32 candidates, one-byte lazy lookahead (`thorough`, what packs are made with),
and exact bit-cost selection among
stored/fixed/dynamic output per 32-KiB block. Prefix lengths come from repeated
lightest-node joins; positive weights are rounded up and halved if a depth
exceeds the format bound, so construction terminates without recursion.
Measured release lazy/greedy output is identical on the 10.2-MB repeated-text
and 6.0-MB phrase datasets; lazy takes 0.1215 s versus 0.1017 s on phrases.
A loose object is written once and made anew when it is packed, so its search is
lighter (`quick`): 4 candidates, no lookahead, and the places inside a match
remembered up to a length of 16. Its size stays within 1.05 of zlib level 1's
(`tools/loose-search-test.py`).
On the 8,000-byte lookahead witness, lazy emits 6,207 bytes versus greedy's
6,610. The matching unit test exercises that decision explicitly; these
measurements justify the policy, not a claim that lazy always improves output.
Block/matcher scratch uses bounded regions; input/output are whole-object
allocations. No pack-streaming claim. Other levels return `unsupported_level`.

52 independent vectors and native/release range tests cover malformed input,
checksums, levels, cap boundaries and consumed offsets. Four actual checked
programs pass with zero unsupported rows. Every corpus loose object (1,067)
and packed entry (31) is inflated, its reconstructed SHA-1 compared with Git,
and all 1,098 objects are rewritten with den and read/fsck'd by Git. The nine
corpus ratios are <=1.0068, below the 1.25 stop. Fixed-only output exceeded the
bar on repeated-zero/text fixtures; preserved evidence drove dynamic selection.
README has measured 100-MB throughput/memory; evidence holds every raw run.

The object store (den#6) uses `deflate(raw, 1, cap)`, validates its own object header, and refuses
other compression levels by name until implemented. It must check the raw
object oid independently of the codec's Adler check. No API signature change
is needed beyond referring to the equivalent `DeflateErrors` alias.

### Settled M0 decisions

- SHA-1 provenance is boreutils b603bb8 as formatted at f87dc76.
- Loose streams compare by raw bytes/oid and valid interoperable
  compression, with measured sizes. Other on-disk artifacts stay exact.
- Fetch/ls-refs use protocol v2; push uses receive-pack framing.

## Harness, evidence and CI

`tools/gate-record --plan` declares each leaf's generated-file inputs. Completed
workspace pruning consumes the remaining plan and refuses to guess when that
plan is missing; required files and directories survive until their last
consumer. The runner regression reproduces the reviewed/strict binary-report
boundary and retains its client. The live SSH host and fixture root are explicit
in the plan, and the client refuses any other.


`tools/corpus` defines 16 repositories: the original nine object/history
fixtures plus ignore, staged rename, modes/symlink, unborn, amend, index-v4 and
edited-rename states. The original nine builders remain unchanged. The two
independent corpus builds compare OID manifests, not inode-dependent stat data.
`tests/cases.json` defines 190 main cases; packed fsck now joins the parity
requirements: 183 parity / 6 named not-yet / 1 version-shape. Final measured
counts remain bound to the corresponding gate captures.
Implemented diff and edited-rename cases require parity and cannot regress to
a named refusal unnoticed. Generated component matrices remain separately
counted. Historical index-and-worktree counts and 636 stat-proof rows are kept
in the history at commit 3281f37; current gate evidence is in the CI artifact's
`target/runs/vc04-evidence/`.

`tools/oracle --filter TEXT` rejects an empty selection; `--strict` rejects
named not-yet results. The normal gate distinguishes those from parity and
shape checks. A reviewed difference binds its case hash, complete stdout,
stderr, status and repository-byte map to a specific reason/issue; no wildcard
or excluded repository path is permitted. The loose-object comparison checks
raw bytes/OIDs and valid bounded compression, retaining compressed captures.
Other bytes and modes remain exact except the six proven index-stat words
described below. Optional read-only index refresh is disabled by the pinned
environment. Empty hook/template fixtures contain no sample scripts.

Recorded earlier witnesses are not the final expanded verification:

| Component | Earlier recorded coverage | Current gate |
|---|---|---|
| Worktree | 186 command cases per native/release tier and an actual checked unit exit | `tools/check-worktree`: units, external client, full repository snapshots and the status scan's path-work counts |
| Ignore | 840 pattern rows per native/release tier and actual checked unit exit; 479 filesystem rows on native | `tools/check-ignore` plus `tools/ignore-filesystem-oracle.py`: precedence, tracked/prefix bypass, relative sources, warnings and no-write checks |
| Commit | 51 native full-repository comparisons after the initial fixes | `tools/check-commit`: CLI state, failure/ref tests and actual checked units |
| Commit formatting | 150 API comparisons | Date/identity/message outputs; **not** 150 CLI stdout/stderr/status parity cases |

The current gates have expanded since those measurements. The combined index
checked-budget refusal and the new bounded stat probe are tracked separately
below. Native/release failures and explicit unsupported rows are never counted
as checked passes.

CI selects PR/full/noop/partial tiers, tests its own planner, and adds the
nonblocking macOS Homebrew-Git field leg at the full tier. Local heavy work
runs under the assigned core-block flock with taskset inside a 12-GiB container.
The complete gate also retains codec/object interop, race/interruption tests,
format checking, corpus reproducibility and the static archive checks.

### Toolchain input identity

`wolf-toolchain.toml` and `den-oracle.toml` retain archive, source and container
pins. At the 0.2.44 pin (2026-12-04) two release-API reads of wolf's release
agree on asset IDs, names and digests, its tag resolves to the pinned commit,
and every pinned archive hashes to its digest (the reads and tag object are in
`notes/pins-0.2.44/`); lupin 0.1.63's two reads and tag are from the 0.2.41 pin,
and the 0.2.35 reads, both kept in the history at commit 3281f37.
These are input identities, not test verdicts.

| Linux x86-64 archive | Release asset ID | SHA-256 |
|---|---:|---|
| wolf 0.2.44 | 829899451 | `2e241838169b101af336ed047301f9e56b6534c256a85f96b7d9ee001d6b85a1` |
| lupin 0.1.63 | 786018755 | `45e71c6f8f577f045312d58be28e70abd5f94f2160740043976da041501df554` |

The oracle executable is Git 2.56.0, SHA-256
`c4848492938c4ebfffbefe1fbbaa68b9af90c86d1f6a20e76816c5ff37fcfa60`.
The wolf archive includes its runtime archive and std tree; do not replace it
with an unstamped plain build. Lupin's tag revision and embedded revision differ
as recorded in the pin file.

## Object API for index/porcelain consumers

`probes/object-client` is an independent package importing the public modules;
its native and release runs exercise real reads, writes, limits and errors.
All byte lists returned by these APIs own their storage. `read` inputs are
not retained. Public Oid fields must still pass validation at every boundary.

```wolf
pub struct Oid { algorithm: str, bytes: List[byte] }
pub fn oid.parse(algorithm: str, text: str) -> Oid ! OidErrors
pub fn oid.from_bytes(algorithm: str, bytes: List[byte]) -> Oid ! OidErrors
pub fn oid.hex(id: Oid) -> str ! OidErrors
pub fn oid.prefix(algorithm: str, text: str) -> str ! OidErrors
pub fn oid.digest(algorithm: str, data: List[byte]) -> Oid ! {unsupported_format}
pub struct Repo { gitdir: str, config: Map[str, str] }
pub fn repository.open(gitdir: str) -> Repo ! RepoErrors
pub fn repository.discover(start: str) -> Repo ! RepoErrors
pub fn repository.init(path: str, bare: bool, branch: str) -> (Repo, bool) ! RepoErrors
pub struct Object { kind: str, data: List[byte] }
pub fn object.identify(kind: str, data: List[byte]) -> Oid ! {bad_header}
pub fn object.read_object(repo: Repo, id: Oid, max_output: int) -> Object ! StoreErrors
pub fn object.write_object(repo: Repo, kind: str, data: List[byte]) -> Oid ! StoreErrors
pub fn object.lookup(repo: Repo, name: str) -> Oid ! StoreErrors
pub fn object.resolve(repo: Repo, name: str) -> Oid ! StoreErrors
pub struct TreeEntry { mode: int, name: List[byte], id: Oid }
pub fn object.parse_tree(data: List[byte], algorithm: str) -> List[TreeEntry] ! TreeErrors
pub fn object.build_tree(entries: List[TreeEntry], algorithm: str) -> List[byte] ! TreeErrors
pub struct Header { key: str, value: List[byte] }
pub struct Headers { fields: List[Header], message: List[byte] }
pub fn object.parse_headers(data: List[byte]) -> Headers ! {invalid_header}
pub fn object.build_headers(headers: Headers) -> List[byte] ! {invalid_header}
pub fn object.parse_commit(data: List[byte], algorithm: str) -> Headers ! HeaderErrors
pub fn object.parse_tag(data: List[byte], algorithm: str) -> Headers ! HeaderErrors
pub fn object.build_commit(tree: Oid, parents: List[Oid], author: str,
    committer: str, encoding: str, message: List[byte]) -> List[byte] ! HeaderErrors
pub fn object.build_tag(id: Oid, kind: str, name: str, tagger: str,
    message: List[byte]) -> List[byte] ! HeaderErrors
pub fn index.parse_v2(data: List[byte]) -> List[TreeEntry] ! IndexErrors
pub fn index.write_tree(repo: Repo, cap: int) -> Oid ! IndexErrors
```

Names above are qualified for the reader; actual declarations use the unqualified
function names in their modules. OidErrors is invalid_oid/unsupported_format.
StoreErrors enumerates framing, checksum, oid, cap, missing/ambiguous and IO rows;
`Unsupported(str)` names unsupported repository/configuration features. Exact
aliases live beside the declarations. `max_output` is inclusive body bytes;
read_object currently caps it at 1,000,000,000, plus bounded compressed overhead.
The pure decoder independently checks consumption, raw header, size and oid.

Installation uses std.fs.link's no-replace guarantee, not replace-capable rename
or an advisory lock. Concurrent writers validate the winner; ordinary errors
remove the exclusive temporary. Abrupt termination leaves a possible orphan
`tmp_den_*`, never a partial object installed under its oid. Directory fsync is
required; unsupported platforms return a row instead of claiming durability.
`write_injected` is an explicit test seam (write/sync/install/directory-sync),
never selected by a production environment variable.

Sync modes (README, "Publication order and mixed use"): `src/fsync/fsync.lu` is
the one place den syncs; `tools/check-sync` fails on a sync anywhere else in
`src/`. `fsync.mode_of(values)` reads `core.fsync` as `git-config(1)` defines
it: `packs` (the default, Git's `committed,-loose-object`), `none`, or
`ordered` for any set naming `loose-object`, `index` or `reference`, for an
unknown component, and for `core.fsyncObjectFiles=true`. `repository.open`,
`repository.detached` and `init` note each repository's mode with
`fsync.note`, and a process keeps the strictest (in `DEN_FSYNC_MODE`, which
`den.lu` clears at start; ordered until a repository is noted).
`fsync.file`, `fsync.descriptor` and `fsync.dir` take a class: `pack` for a
pack den writes (`pack/install.lu`, `pack/ingest.lu`,
`repository.secure_pack_files`, a local clone's copied packs), `ordered` for
every other sync. The fences below keep every lookup in every mode and skip
only the syncs.

Publication order (README, "Publication order and mixed use"):
`repository.secure(repo, ids)` syncs each named object's file, then its
directory (fan-out or `objects/pack`), then `objects/`, every lookup before any
directory sync; missing is `not_found` before any sync, and a loose object
removed meanwhile is looked up again in the packs. `secure_packs` takes a
caller's pack session; `secure_injected` fails a stage for tests;
`secure_pack_files(gitdir, idx_paths)` secures whole packs. `pack.session_holder`
names the pack that holds an object. `write_object`, `write_injected` and
`write_loaded` secure an object they find stored before returning its id.
`stored_secured(reader, ids, trusted)` answers which of a children-first tree
batch are stored, securing as one set those `trusted` (the valid TREE records of
the index as read) does not name; the caller writes the rest with
`write_missing`. `stored_secured_inside(reader, ids, trusted, inside)` also
leaves unsynced the trees `inside` names: a merge's, cherry-pick's or revert's
endpoint trees, which `worktree.flatten_tree_kept`,
`worktree.flatten_compared_kept`, `mergetree.files_kept` and
`mergetree.compared_work_kept` keep as they read them. `must_secure` says that a blob the index as read already names
needs no securing where it is stored; `write_placeholder` secures none for an
intent-to-add entry's empty blob. A command that writes several loose objects
keeps one `writer`: the repository opened once, its pack indexes, and the match
tables, each object given to `write_known` with the name its caller computed
(`add` for blobs, `index.write_trees` for the trees of commit and write-tree). One private switch each: whether found bytes
are synced (`repository`), and whether index records are trusted (`object`).
The fetch's one fenced set is taken in `fetch_selected`, after its objects are
stored and before it returns to the callers that write refs and `FETCH_HEAD`:
the tips it did not receive. `publish_received_observed` says how the received
ones were published (loose, in a pack it installed, or in one installed
before), and `repository.secure_root` syncs `objects/` alone after an install
when no tip needs a fence.

These object APIs remain available to the index and porcelain modules.
`parse_v2` is a legacy flat-v2 compatibility reader, not the interface for new
nested consumers. `index.write_tree` now writes nested trees and refreshes TREE
under index.lock. Generic headers/messages remain byte-lossless; UTF-8 repair
belongs only at commit creation command edges. Configuration and deterministic
date/message parsing have their own APIs below. `object.resolve` is a legacy
low-level name helper; command expressions use `revision` below. No production
Git/shell dependency exists.

## Packed storage boundary (den#26)

`pack.Body {kind, data}` is owned. `read_object(gitdir, full_name, cap)` and
`prefix(gitdir, prefix)` are the adapter's pack-side operations; callers should
normally use `object.read_object` and `object.lookup`. `prefix` returns at most
two distinct matching names, sufficient to determine ambiguity. No zero or
negative offset is an absence sentinel in the file format. Internal map misses
are checked before addressing entries.

Full idx-v2 verification validates SHA-1, exact length, fan-out counts against sorted
unique names, 32-bit offsets and referenced 64-bit slots. Packs require version
2, matching counts, distinct in-range offsets and first entry at byte 12. A
streaming SHA-1 validates the complete pack and its binding to the index. Entry
reads validate CRC-32 over header/reference/zlib bytes, exact inflated size and
consumption, then the reconstructed canonical object OID. OFS references must
land on an indexed earlier boundary; REF references stay inside the same pack,
including forward bases. Thin references and cycles fail by name.

`pack.apply_delta(base, instructions, cap)` is a pure owned-output API with
`DeltaErrors = {invalid, limit}`. It validates both variable-length sizes,
optional little-endian copy fields, zero copy-size meaning 65,536, nonzero insert
opcodes, base ranges and exact target size. `pack.crc32(bytes)` implements the
reflected IEEE/zlib polynomial. These small boundaries have an actual-checked
program; full filesystem pack scans are native/release witnesses, not checked
memory measurements.

File reads and pack hashing use reclaimed offset windows. Ordinary index
opening keeps the fixed header/fan-out and pack checksum only, checks framing,
monotonic fan-out and length, and does not hash the index. Name lookup uses
fan-out plus binary search through two reusable 1-KiB windows (whole-index
scans use 64-KiB ones); CRC and offset fields are read by position. Batch reads
(`session_cached`, `session_read`, `session_contains`) try packs most recently
answering first, as Git does. A session holds at most 64 index descriptors
(`hold_index`: `session_open` at load, batch reads as they try each pack) until
`session_release`; every batch reader releases at the end of its scope
(`object.release`), and a repository's opened session keeps its own for the
command. There is no application-sized index byte/count
cap or separate pack-count refusal. Full verification keeps compact numeric
offset/order/depth metadata per object and borrows one index descriptor for
the scan. Offset and slot numbers are separate full-width values.

Inflated entries and bodies still cap at `object_limit()`, currently 512 MiB;
compressed entries at that plus a sixteenth and 64 KiB.
Reconstruction charges cumulative encoded, inflated and target sizes against
three objects' worth and allows 64 delta links. These remaining payload
accounting bounds are neither Git format limits nor peak-RSS guarantees:
owned copies and codec scratch add memory. Directory scanning still caps 8,192 entries because the standard
library returns a whole entry list. This is a streaming-iterator prerequisite,
not a claim of constant directory memory. No persistent verification cache is
used: full checks rescan checksums, while ordinary reads check the pack binding
and selected entry. A regular pack can be visible before its index. Readers
retry such a listing once, then search the indexed packs; abbreviation counts
and prefix searches use their visible names. A full-ID miss in an incomplete
listing still reports `pack missing index`, as does inventory. An index without
its pack, an unsupported format, corrupt data or a remaining limit is a named
`Unsupported` error.

Loose objects retain precedence. Prefixes merge loose and packed identities,
including duplicates across packs. Writers verify and reuse an already-packed
object instead of adding a duplicate loose file. `.keep` files do not hide packs;
`.rev` and `.mtimes` sidecars are unnecessary for these reads. Multi-pack-index
and bitmaps refuse by name. Revision grammar is layered above this store;
protocol/thin-pack support is not exposed here; construction is described above.

The mandatory `tools/check-pack` independently writes valid/corrupt structures,
reads every oracle-listed object from 34 fixtures (2,442 object comparisons per
native tier), requires all six packed entry types, and checks Git fsck/verify-pack.
The history/refs/merge/replay matrices also run against packed clones, retaining
every file and each inherited refusal. Packing checks the object namespace in
both directions, including unreachable objects. Large-offset table decoding is
exercised with small synthetic packs; no multi-gigabyte IO benchmark is claimed.

## Index and ignore consumer API

The index module now owns full v2/v3/v4 records. `Index` contains version,
entries and extensions; `Entry` contains nine u32 stat words in place, the mode,
algorithm-tagged OID, flags, extended flags and an owned raw byte path.
`parse` checks framing, bounds, checksum, names/stages/order, padding and
extensions. `serialize` preserves selected v3, while `serialize_for_write`
implements Git's v2/v3 downgrade/upgrade policy. Version 4 remains version 4.
The legacy `parse_v2` API keeps its flat stage-zero contract.

`begin(repo, cap, version)` acquires index.lock before reading. An existing
index retains its version regardless of this argument: 0 means default v2 for
a missing index, and 2/3/4 choose only a missing index's initial version. To
convert an existing index, set `tx.value.version` explicitly; the transactional
v2/v3 write policy still applies. This matches `index.version`, not an implicit
conversion on every command. Immediately `defer abort(mut tx)` and never copy a
live transaction.

`prepare(mut tx)` serializes, writes, syncs and closes index.lock without
publishing it. `install(mut tx)` atomically renames that prepared lock to index
and syncs the directory. `commit(mut tx)` combines both; ordinary failures
clean only this transaction's lock. An install directory-sync error means the
complete new index is already visible. Preparation leaves an active owned
transaction with a closed fd; abort can still discard it. The split boundary
lets `commit -a` prepare its index before ref CAS and install only afterward.
No API promises a multi-file atomic commit.

```wolf
pub fn index.begin(repo: repository.Repo, cap: int, version: int) -> Transaction ! IndexErrors
pub fn index.abort(mut tx: Transaction)
pub fn index.prepare(mut tx: Transaction) -> () ! IndexErrors
pub fn index.install(mut tx: Transaction) -> () ! IndexErrors
pub fn index.commit(mut tx: Transaction) -> () ! IndexErrors
```

TREE and REUC
are validated and preserved; UNTR, FSMN, EOIE, IEOT, sdir, link and unknown
extensions refuse by name. `record_undo` saves higher stages in sorted REUC;
`replace_entry` with stage zero and `remove_path` invoke it before dropping
unmerged entries. `conflict_entry` creates validated zero-stat stages 1/2/3.
The `add` consumer resolves conflicts; other mutation consumers retain their
own higher-stage guards until their operation-specific semantics are measured.

`replace_entry`, `remove_path` and `invalidate_tree` maintain sorted entries
and invalidate affected TREE ancestors. `build_trees` returns owned child-first
tree bodies, root OID and TREE bytes. `write_tree` validates referenced objects,
publishes the trees and refreshes TREE under the transaction; it is no longer
a read-only index operation. Intent-to-add entries are omitted from trees,
with invalid ancestor cache records retained. `entry_from_stat`/`fresh_entry`
map a full regular-file record and explicit canonical mode; `entry_from_lstat`
requires actual symlink metadata. Callers own core.fileMode/core.symlinks policy.

The stat comparison canonicalizes **exactly six words**: ctime seconds and
nanoseconds, mtime seconds and nanoseconds, dev and ino. Each word must first
match the corresponding tool's own worktree lstat. Mode, uid, gid and size are
always compared byte for byte between the tools. All ten words remain recorded.
This adopted stat-proof policy handles --chmod without a wildcard or invented
physical-mode proof. `tools/index-proof.py` binds proof rows to entry path,
stage and original stat words; a recomputed checksum cannot excuse corruption.
Original checksums are verified first. Only the canonical comparison copy's
checksum is recomputed after the six proven words are changed.

`ignore.parse` owns rules from binary content. `matches` checks one node;
`evaluate` checks parent exclusions and precedence. `query` takes Repo,
worktree root, canonical relative path and lstat directory status; it is
explicitly untracked, with `query_tracked` providing an explicit tracked bypass.
The result carries matched/source/1-based line/effective pattern/physical
original line/negated/ignored. `format` renders verbose/plain/NUL records;
pattern bytes are raw, while source/operand quoting is controlled separately.
NUL ends the effective pattern on its physical line, not the file. The original
retains BOM/NUL-tail provenance; the effective first-line pattern omits a BOM.

`query_with_warnings(..., mut warnings: List[str])` and
`query_tracked_with_warnings(..., tracked, mut warnings)` append complete
nonfatal diagnostic lines without LF, once per source across a caller's
operation list. They never print, clear existing diagnostics, or follow a
symlink .gitignore. A warning remains available if a later query fails. Silent
compatibility wrappers discard their local warning lists. Tracked bypass and
excluded-parent early stop load no deeper ignore sources and add no such
warnings. Other symlink ancestors are refused. Configured relative global
sources retain their spelling for output but are opened relative to the
explicit worktree root; tilde/default absolute sources are unchanged.

The matcher uses iterative O(pattern-atoms × path-bytes) DP, not recursive
backtracking. Sources are bounded at 16 MiB each; ~user expansion is refused.
Filesystem path inputs remain str-limited, even though matching is binary.

```wolf
pub fn ignore.query_with_warnings(repo: repository.Repo, worktree: str, path: str,
    is_dir: bool, mut warnings: List[str]) -> Match ! IgnoreErrors
pub fn ignore.query_tracked_with_warnings(repo: repository.Repo, worktree: str,
    path: str, is_dir: bool, tracked: bool, mut warnings: List[str]) -> Match ! IgnoreErrors
```

Independent packages exercise these boundaries in probes/index-client,
probes/ignore-client, probes/worktree-client, probes/commit-format-client and
probes/commit-client. Follow-on consumer requirements are listed below; these
APIs do not implement revision walking or every index extension.

## Worktree and commit consumer APIs

`Context {repo, root, cwd, prefix}` distinguishes the worktree root from gitdir
and command cwd. `discover` handles gitfiles, explicit GIT_DIR/GIT_WORK_TREE and
core.worktree, but refuses bare-worktree commands and GIT_INDEX_FILE. Paths
are owned root-relative bytes after normalization; ordinary porcelain pathspec
magic/globs remain named refusals. `check-ignore` uses literal normalization,
so metacharacters in an operand do not become wildcard selections.

`FlatEntry {path, mode, id}`, `FileState {path, mode, id, data, stat, kind}`,
`StatusRow {path, original_path, x, y, ignored, untracked}` and
`Snapshot {context, head, index, head_entries, assumed, files, directories,
rows, walk_lookups, row_lookups, merge_counts, sort_counts}` own their data (`Lookups
{calls, compares}`: a status scan's counts, `no_lookups()` elsewhere). File content and symlink target bytes are distinct; no followed
referent is used as link metadata. `assumed` says that `head_entries` are the
index's own, taken for HEAD's because the index's TREE extension names HEAD's
tree. The extension can be false: `index_holds` checks the paths a transition
would replace or `rm` would remove, and `staged_shown` asks before a cherry-pick,
a revert or a rebase.
`index_holds` first tries `index.record_proves`, which hashes the trees the
entries make and reads no object; it can only prove a yes. `tree_holds` answers
the rest from HEAD's trees. `Head` represents unborn/attached/detached
state and optional checkout-origin data without writing HEAD.

Key operations, with error aliases defined alongside their declarations:

```wolf
pub fn worktree.read_index(ctx: Context) -> index.Index ! WorkErrors
pub fn worktree.flatten_tree(repo: repository.Repo, id: oid.Oid) -> List[FlatEntry] ! WorkErrors
pub fn worktree.scan(ctx: Context) -> Snapshot ! WorkErrors
pub fn worktree.scan_index(ctx: Context, value: index.Index) -> Snapshot ! WorkErrors
pub fn worktree.scan_with_warnings(ctx: Context, include_untracked: bool,
    mut warnings: List[str]) -> Snapshot ! WorkErrors
pub fn worktree.scan_index_with_warnings(ctx: Context, value: index.Index,
    include_untracked: bool, mut warnings: List[str]) -> Snapshot ! WorkErrors
pub fn worktree.stage_paths_with_warnings(ctx: Context, mut value: index.Index,
    paths: List[List[byte]], options: AddOptions, mut warnings: List[str]) -> List[List[byte]] ! WorkErrors
pub fn worktree.query_ignore_with_warnings(ctx: Context, operand: str,
    no_index: bool, mut warnings: List[str]) -> ignore.Match ! WorkErrors
pub fn worktree.tracked_for_ignore(value: index.Index, path: List[byte]) -> bool
pub fn worktree.render_status(snapshot: Snapshot, options: StatusOptions) -> List[byte] ! WorkErrors
```

Attribute guards are shared by worktree commands and ordinary diff/history.
`attributes_refusal` checks unsupported tokens, not file content. `check_attributes`
checks root/info sources and unsupported global attribute files, not unrelated
checkout configuration for pure history readers. `attributes_directory` validates a
directory's sources and reports whether text rules could invalidate stat-only
comparison. `text_path_policy` caches that result for tree/index readers.
`has_crlf` tests adjacent bytes, and `check_text_content` refuses by attribute and
path when a CR-LF body would require cleaning; an LF body pays only the byte scan.
`attributes_directory_modes` reports, per directory, whether a text rule and
whether identity-breaking metadata may apply (`path_modes` caches it for a
path-ordered batch through a `DirectoryModes`); `check_path_identity(ctx, path,
value, caches)` refuses such metadata for one regular path through one resolver
created on first use and shared by the caller's batch.

`attribute_policy.lu` holds the one resolver. `attribute_cache(ctx)` compiles
`info/attributes` and each directory's rules once per operation; an object
reader (and its pack session) is made only to read an attributes file's index
fallback, never once per directory scanned;
`attribute_policy_cached(ctx, path, value, cache)` returns `Attributes`: text,
eol, legacy crlf, diff, merge, filter, conflict-marker-size, ident and encoding
fields, resolved root to leaf and then `info/attributes`, every token applied in
order so the `binary` macro expands in place. `attribute_text(value)` is the text
state a decision uses: a specified text field wins over crlf, and `-crlf` alone is
`-text`. `configured_attribute_driver(ctx, family, name)` is true when the merged
configuration holds any `family.name.*` key; `diff_driver_binary(ctx, driver)`
maps a configured `diff.<name>.binary` to binary for counts. A missing worktree
attributes file falls back to its index blob, except where only commits are
compared (`diff A B`, `log`, `show`, `stash show`). The byte lexer is shared: CR
separates tokens, NUL ends its physical line, and a closing C quote ends the
initial pattern token without requiring following whitespace. Quoted patterns are
C-unquoted; ASCII pattern/base/path folding honors `core.ignorecase`, including
bracket membership.

`-text` keeps raw bytes. Forced text, auto text and unspecified text remain
distinct states. `auto_binary` exposes the measured whole-body Git 2.56.0 binary
classification without normalizing bytes: NUL or lone CR is binary; otherwise
non-printable bytes exceeding `printable / 128` are binary. Backspace, tab, form
feed, ESC and high bytes count as printable; CR/LF do not enter that denominator.
One final SUB byte is discounted from the non-printable count. Streaming guards
carry CR, counts and the final byte across chunks, deciding density only at EOF.
The pinned `tools/auto-binary-test.py` fixtures check the exact boundaries with
hash-object, add, checkout and status, including non-UTF-8 bodies.

Auto binary bodies retain raw bytes. Text-classed CR-LF bodies and forced
text/eol-only CR-LF bodies still refuse; this is not text normalization.
`eol=crlf`, unknown text values, crlf set without text, `ident`,
working-tree-encoding and configured filters remain named refusals. Diff
rendering, stats and commit summaries take each change's diff field: `-` binary,
`+` text, a name the content detection unless `diff.<name>.binary`; the built-in
funcname drivers and configured drivers refuse by name in patch output only.

`PlannedAttributes` preflights incoming metadata with the operation's batch object
reader before publication. A whole-tree transition uses its target sources; a
restore overlays selected worktree metadata on the remaining sources and computes
post-operation index fallback separately. A worktree-only metadata deletion can
therefore expose the retained index rule. Current `info/attributes` still wins.
`merge_check_supplied(ctx, value, target, supplied)` accepts an OID-keyed map of
unpublished blob bodies for read-only safety checks. Each supplied identity is
verified; revert uses it rather than publishing a synthesized blob just to inspect
its content. Staged-only restore also validates incoming index-fallback metadata
when every selected body is LF.
Case-folding filesystem aliases are distinguished from pattern case folding by a
read-only check of the worktree's administrative entry. Metadata files retain the
1,048,576-byte bound; retained incoming payload plus info metadata is bounded at
16,777,216 bytes, with named limit errors rather than an unbounded snapshot.

Scan/read operations do not refresh the index or acquire its write lock. The
`status` command refreshes it, as Git's does. After its scan, when an entry it
read is stat-dirty with its content and mode unchanged, it writes the index
again under index.lock with those entries' fresh stat words. When no entry is,
it takes no lock; Git takes one and drops it. A lock another process holds, or
an index that changed since the scan read it, leaves the index as it was.
`GIT_OPTIONAL_LOCKS` turns the refresh off, read as Git reads a boolean
(integers included; a bad value is fatal), and so does `--no-optional-locks`
before the command. Git's diff refreshes whatever the variable says, and den's
does too. `tools/status-refresh-test.py` holds all of this to Git.
`include_untracked=false` skips ignore queries and untracked file-body reads,
not just their displayed rows. `compare_status_with_warnings` offers the same
control when comparing caller-supplied snapshots. Silent compatibility wrappers
remain for scan/index-scan, comparison, staging and ignore queries. Command
callers share one warnings list and flush once, including before fatal returns.
Tracked ignore bypass includes indexed descendants under a literal directory
prefix; `no_index=true` does not read the index at all.

A directory the walk may not list (den#80) is Git's `warning: could not open
directory 'DIR/': Permission denied` in the caller's warnings list when untracked
files are wanted, and is walked as empty; the tracked paths below it are looked up
by name. For status a denied lookup is `PATH: Permission denied`, placed before
the walk's warnings, and an unchanged `FileState` (`kind` -1, no stat); a full walk
refuses it by name. An entry a directory lists but that cannot be looked up is,
for status, an untracked path of the listing's kind, and for a full walk
`fatal: unable to stat 'PATH': Permission denied`. Subdirectories are entered depth
first in the host's listing order. Each walked directory carries the range of index
entries beneath it, found within its parent's, and the walk looks each path it
visits up in that range alone, comparing past the directory's own prefix; the rows
look each file up onward from where the last file's lookup landed (the files are
in path order by then). The walk sorts its files by the index position each
lookup found (twice a tracked path's position, plus one; twice the position an
untracked path would take), comparing paths only between untracked files that
share a position. The rows' merge of HEAD's entries with the index's takes a
position as one path on both sides when HEAD's entries are the index's own
(the cache tree names HEAD's tree), checks for further stages only after a
conflict entry, and passes each matched file. `Snapshot.walk_lookups`,
`row_lookups`, `merge_counts` and `sort_counts` count that work and its compares;
`probes/status-phases` prints them (`paths` lists the files), and
`tools/status-lookups-test.py` (through `check-worktree`) bounds them on its
600-path fixture: 8 and 5 compares a lookup (a whole-index search takes 10.2),
3 a merge step (7.0 before), 1 a sorted file (6.4 for a merge sort of the paths),
with the files in path order. `stage_paths_with_warnings` leaves an ignored
directory with no tracked descendant unopened unless `force`; the ignore reader
warns `unable to access 'DIR/.gitignore': Permission denied` and reads no rules
there.

For edits, callers own begin/abort/commit around `stage_paths`, `remove_paths`,
`plan_moves`/`move_paths` or `restore_paths`. `AddOptions`, `RemoveOptions`,
`RestoreOptions` and `MovePlan` make the selection explicit. The index lock
is not a promise of atomic rollback for a series of worktree file operations.

`commit_format` is pure: `Date {seconds, offset}`, `Identity {name, email,
date}`, `parse_date`, `date_text`, `make_identity`, `parse_author`,
`parse_identity`, `identity_text`, `cleanup_mode`, `comment_marker`, `cleanup`,
`paragraphs`, `file_message` and `message_empty`. Callers supply environment,
configuration and default offset; cleanup preserves binary message bytes.
Clock-relative dates, unsupported identity search and input/size limits have
explicit rows. Command-edge UTF-8 repair is not part of these pure APIs.

`commit.reflog_line` builds owned bytes; `publish_ref` publishes an attached
branch or detached HEAD, with exclusive locks and an expected-old-OID recheck.
An unchanged packed branch is not unpacked. It never writes ORIG_HEAD. Reflog appends and ref/index publication are not one
multi-file atomic transaction: later IO failure can leave earlier log bytes.
`commit.subject` formats the human first paragraph; `reflog_subject` uses only
the first physical line, before command-edge UTF-8 repair. FORMATS describes
same-OID amend logging and the normal-versus-`-a` index lifecycle.

### Rename scope and follow-on consumers

`rename.pair` now supplies staged status, commit summaries and diff. Exact OID
matching precedes approximate regular-file scoring. Nonregular files pair only
by exact OID/type; executable-bit changes remain regular-file compatible.
Candidate pools contain deletions and additions, plus modified retained
sources when copies are requested. Unique-basename preselection, four best
candidates per destination, stable slot ties and rename-before-copy assignment
are independently measured. No source/destination index is an absence sentinel.

Commit's metadata-only preview counts unmatched paths, not modifications,
without retaining a second edit list or reading unpublished `-a` blobs.
The detail-only pass after a pull or merge skips unchanged names and modes,
including content changes that the stat has already counted. Quiet
commit skips display work. Nonquiet summaries count actual OID differences,
even when a hash collision yields a 100-percent content score. The pairer is
bounded at 2,000 candidates per side and body scoring at 1,000,000,000 bytes per
file. Without a source or destination there is no search; changed retained
sources still count for copy detection. A summary counts each pair with
`difftext.counts`, in a region of its own. The command checks the modes and
retains edit positions for wide summaries, then emits detail rows in roughly
64 KiB chunks after publication. The library APIs still return owned bytes.

History (den#17) should reuse lossless object headers, `head`, `flatten_tree`, owned rows and
the new pure diff consumer API below. `diff.collect`/`render` never refresh the
index; the CLI's separately measured optional refresh must not be imported into
log/show. Revision walking and pretty-history policy remain independent.
Amend retains all parents; merge-amend summaries are not a guessed first-parent
shortstat. General revision grammar and higher-stage mutation remain outside
these APIs. There is no production Git/shell dependency.

### Configuration boundary and key census

`ConfigEntry {key, value, implicit}` preserves raw assignments. `parse_config`
handles section/subsection case, quoting, escapes, continuations and implicit
booleans. `configuration` loads system/global/repository/runtime scopes in that
order; GIT_CONFIG_NOSYSTEM suppresses system reading. GIT_CONFIG_SYSTEM and
GIT_CONFIG_GLOBAL select their files; explicit GLOBAL replaces XDG/HOME defaults.
GIT_CONFIG_COUNT/KEY_n/VALUE_n override file values. Includes/includeIf refuse
by distinct names. Repo.config remains a last-value scalar map (implicit=true);
`config --get` preserves raw implicit output as an empty line. The
`configuration_diagnostics`/`check_config` boundary carries contextual CLI
errors without changing object APIs' RepoErrors. Files are capped at 1 MiB and
runtime pairs at 65,536. The reader feeds the bounded config writer described above.

Keys currently consulted (canonical matching is case-insensitive except quoted
subsections); entries marked refusal controls do not imply feature support:

| Consumer | Keys |
|---|---|
| Repository / init | `core.repositoryFormatVersion`, `extensions.objectFormat`, `core.bare`, `core.worktree`, `init.defaultBranch`, `init.templateDir`; unknown `extensions.*` refuse |
| Loose storage | `core.compression`, `core.looseCompression` |
| Worktree / ignore / index | `core.fileMode`, `core.symlinks`, `core.ignorecase` (attribute pattern matching; whether a transition drops a clean staged file in a new path's way, or refuses it as untracked), `core.excludesFile`, `core.quotePath`, `index.version` |
| Status | `status.short`, `status.branch`, `status.showUntrackedFiles`, `status.relativePaths`, `status.renames`, `advice.statusHints`; `branch.<current>.merge` triggers the unsupported upstream-tracking path |
| Diff | `diff.context`, `diff.indentHeuristic`, `diff.renames`, `diff.autoRefreshIndex`, `diff.statNameWidth`, `diff.statGraphWidth`, `core.abbrev`, `core.quotePath`, `core.fileMode`, `core.symlinks` |
| Add diagnostics | `advice.addEmptyPathspec`, `advice.addIgnoredFile`, `advice.updateSparsePath` |
| Commit identity / message / logging | `user.name`, `user.email`, `author.name`, `author.email`, `committer.name`, `committer.email`, `i18n.commitEncoding`, `commit.cleanup`, `core.commentChar`, `core.commentString`, `core.logAllRefUpdates` |
| Refusal / editor controls | `core.autocrlf`, `core.attributesFile`, `core.hooksPath`, `commit.gpgSign`, `core.editor`; attributes, nonempty hooks, signing and actual editor execution remain unsupported |

The generic --get command can retrieve any well-formed key; this is not a claim
that every Git option affects den. Environment identity/date overrides and
EMAIL/EDITOR/VISUAL/TZ are resolved by the commit command, not the pure format
module (TZ through `commit.local_zone`, den#84). User hooks/editors are never executed.

### Checked-machine and compiler limits

The combined `src/index_test.lu` checked program exhausts the pinned mem-phase
step budget; `index-combined-checked-budget.json` retains its unsupported
verdict. Five bounded actual-checked programs are wired into `tools/check-index`:
format, flags, trees, malformed input and stat mapping. All five recorded
exit(0) in the full gate. Native and
release still run the complete unit and independent filesystem/oracle suite.
The ignore, worktree, commit-format and commit unit programs also recorded
actual-checked exit(0). `final-gate.log` and `final-inputs.json` bind these
results to the source files; no runtime source was changed after that gate.

wolf-lang#927 tracks a native compiler gap when copying a lent str.bytes()
read parameter into a returned value. `probes/index-view-direct` refuses with
build exit 4, while `probes/index-view-bound` builds; both actual-checked probes
exit(0). Explicit byte materialization at owned-return boundaries is the narrow
workaround. The diagnostics are kept in the history at commit 3281f37; this is
not evidence that every native copy is broken or a substitute for checked
verification.


## Diff consumer boundaries (den#12)

The pure similarity API remains independent of filesystem and presentation:

```wolf
pub error DeltaErrors = {invalid, limit}
pub struct Similarity { common: int, maximum: int, units: int, percent: int }
pub fn delta.binary(data: List[byte]) -> bool
pub fn delta.span_counts(data: List[byte]) -> Map[int, int] ! DeltaErrors
pub fn delta.similarity(before: List[byte], after: List[byte]) -> Similarity ! DeltaErrors
pub fn delta.similarity_with(before: List[byte], after: List[byte], slots_from: int) -> Similarity ! DeltaErrors
```

It owns returned storage, limits inputs to 1,000,000,000 bytes (past 1 MiB a
side its weights sit in one slot per bucket, `similarity_with` naming the
threshold; the sums are the Maps'), uses original size as the
denominator and returns a 60,000-unit score plus floored percentage. Exact byte
identity, including two empty inputs, scores 100; unequal chunks may collide.
The native and release external clients each match all 1,510 inherited records
(123/300/522/90/301/174) and 24 newly isolated projection collisions. The checked
unit verdict is independently `exit(0)`.

```wolf
pub struct Candidate { path: List[byte], mode: int, id: oid.Oid,
    data: List[byte], retained: bool }
pub struct Options { enabled: bool, copies: bool, threshold: int }
pub struct Pair { source: int, destination: int, units: int,
    percent: int, is_copy: bool }
pub fn rename.defaults() -> Options
pub fn rename.exact(before: List[Candidate], after: List[Candidate],
    options: Options) -> List[Pair] ! RenameErrors
pub fn rename.pair(before: List[Candidate], after: List[Candidate],
    options: Options) -> List[Pair] ! RenameErrors
```

`RenameErrors` is invalid/limit/invalid_oid/unsupported_format. Inputs may be in
arbitrary order; returned indices address the supplied lists. `exact` ignores
body data, supporting lazy reads. `pair` repeats the exact stage internally:
do not concatenate its results with `exact`. Retained sources are modified
paths, not arbitrary unchanged files. Threshold 100 requests exact OIDs,
not a colliding inexact score of 100. Default matching is enabled at 50 percent.
The mandatory pairer gate covers 267 candidate matrices and 1,044 full-state
status/commit comparisons per native tier; native/release/checked tests are
separate evidence rows.

```wolf
pub struct Line { start: int, end: int, hash: int }
pub struct Edit { old_start: int, old_count: int,
    new_start: int, new_count: int }
pub fn difftext.lines(data: List[byte]) -> List[Line] ! DeltaErrors
pub fn difftext.edits(before: List[byte], after: List[byte]) -> List[Edit] ! DeltaErrors
pub fn difftext.edits_with(before: List[byte], left: List[Line], after: List[byte], right: List[Line]) -> List[Edit] ! DeltaErrors
pub fn difftext.counts(before: List[byte], after: List[byte]) -> Counts ! DeltaErrors
pub fn difftext.repeated(data: List[byte]) -> bool ! DeltaErrors
pub fn difftext.hunks(before: List[byte], after: List[byte],
    context: int, indent: bool) -> List[byte] ! DeltaErrors
pub fn diffbinary.patch(before: List[byte], after: List[byte]) -> List[byte] ! BinaryPatchErrors
```

`difftext` uses byte lines, including LF, and verifies line equality after a
hash prefilter. It keeps a bounded Myers trace; direct empty-side edits avoid
that search. General searches cap at 2,000 changed lines, inputs at
1,000,000,000 bytes with any number of lines, context at 200,000. `repeated`
answers whether a line occurs twice, comparing the bytes of lines whose hashes
collide. Invalid arguments and limits are explicit rows.
`counts` gives a minimal script's inserted and deleted line counts from the
forward pass alone (one row of furthest reaching points, never the trace), so
in space linear in the inputs and with no bound on changed lines or on lines;
the common prefix and suffix are matched first, and lines whose hash the other
side lacks are set aside. Stats count with it (den#105). Its counts are
minimal. Git's default diff is not always: on dense random edits of text drawn
from a few distinct lines it counted 3,788 and 3,800 where `--minimal` (and
den) count 3,784 and 3,796; on generated tables and real parser files the
two agree.
Its default boundary ranking matches 676/684 measured hunk outputs; the oracle
changes output in 56/684 when its indent heuristic is disabled. The remaining
seeded-21/seeded-116 cases at four context widths are fixed full-input/output
records in `tests/review/diff-hunks.json` (a proposed difference). Every generated
patch, including those eight records, is independently applied forward and
reverse to reconstruct exact bytes. These eight are not parity passes.

`diffbinary.patch` returns the complete `GIT binary patch` body, not ordinary
headers, with errors invalid/limit and 16-MiB input bounds. The binary-patch rule
was refined by analogy to R4c: literal/delta selection and delta payload
lengths belong to the representation; literal target lengths, blob sizes/OIDs,
framing and forward/reverse application are checked independently. The original
corpus is 55/150 byte-identical; the expanded corpus is 154/250, with 96 fixed
capture-bound representation differences, not parity. The strict byte gate
remains report-only red. A new/changed capture fails the accepted gate.

```wolf
pub struct File { path: List[byte], mode: int, id: oid.Oid, data: List[byte] }
pub struct Change { before: List[File], after: List[File], status: str, percent: int }
pub fn diff.defaults() -> Options
pub fn diff.configured(ctx: worktree.Context) -> Options ! worktree.WorkErrors
pub fn diff.changes(before: List[File], after: List[File], options: Options)
    -> List[Change] ! worktree.WorkErrors
pub fn diff.collect(ctx: worktree.Context, options: Options)
    -> List[Change] ! worktree.WorkErrors
pub fn diff.render(ctx: worktree.Context, changes: List[Change], options: Options)
    -> List[byte] ! worktree.WorkErrors
pub fn diff.render_known(ctx: worktree.Context, changes: List[Change], options: Options,
    known: List[List[str]]) -> List[byte] ! worktree.WorkErrors
pub fn diff.collect_render(ctx: worktree.Context, options: Options)
    -> List[byte] ! worktree.WorkErrors
pub fn diff.run(args: List[str]) -> int
```

These qualified signatures distinguish modules; `diff.Options` is the display
record in `src/diff/model.lu`, not `rename.Options`. `configured` reads config,
COLUMNS and terminal size without publishing state; plain `defaults` is pure.
Endpoints must be sorted by
unsigned path for `changes`; each Change side is an owned zero/one file list.
`collect` handles worktree/index, cached HEAD or a named endpoint, two loose/packed
commits/trees and two blobs. Aggregate body input is limited to 128 MiB per
endpoint. `diff.resolve` now delegates to the shared evaluator. The command
expands standalone dotted endpoints through `revset.endpoints`; importing
`collect` clients supply two normalized endpoint spellings, not a commit set.

Only `run` performs documented `diff.autoRefreshIndex` work: a selected stale
but content-equal entry triggers refresh of all unchanged entries. Foreign
index locks suppress it silently; cached/two-object forms do not refresh.
Disabling auto-refresh also preserves Git's stat-only name-list behavior.
The matrix uses the adopted six-word per-file stat proof, never a wildcard index
normalization. Pure collect/render is exercised from `probes/diff-client`.

All component checks are mandatory in `tools/gate`. New captures are collected
under the workflow's existing `target/runs` artifact path on success or failure.
The historical `probes/hunk-prototype` is frozen evidence, not a consumer API.
The final full local gate passed with 234 functional input hashes unchanged.
Per native tier: 336 basic display, 575 endpoint/pathspec/width, 66 refresh and
12 external-API comparisons agree exactly (the refresh comparison uses its
proved six-word canonicalization). The 684 hunk and 250 binary comparisons
retain their separately counted differences above. `final-counts.json` derives
all counts from captures; four new unit programs report actual-checked exit(0).
Ninety separate pipe/private-PTY cases per tier measure COLUMNS, window sizes
and explicit width overrides; explicit zero width means 80, not terminal width.
Per-file patch/count scratch is reclaimed by explicit regions; this is a
bounded whole-file implementation, not a streaming-memory benchmark claim.


## History consumers (den#17)

`walk.Commit` owns its OID, tree OID, ordered parent OIDs, lossless
`object.Headers`, committer timestamp and encoded input size. `walk.parse`
validates a bounded SHA-1 commit without changing its raw message or unknown
header continuations. `walk.read` reads one loose or packed commit. `walk.collect(repo,
starts, max_count, skip, max_nodes, first_parent)` visits each reachable commit
once, selecting the greatest committer timestamp from the active frontier and
retaining enqueue order on ties. Its node budget is explicit; commit data is
limited to 128 MiB in aggregate. Author dates never determine default order.
No index, ref or reflog is written.

`pretty.date`, `shown`, `person`, `identity_time`, `message`, `render` and
`user_format` are presentation boundaries (identities: see "Identities as Git
reads them (den#75)").
Raw objects remain unchanged. The renderer receives caller-computed unique
abbreviations (commit, then ordered parents), checks their prefixes, and uses
`commit.subject` for human one-line summaries, not `commit.reflog_subject`.
Default output preserves leading/internal message bytes, trims trailing ASCII
whitespace, expands ASCII tabs, and distinguishes empty messages from a blank
paragraph. NUL terminates presentation only. Non-UTF-8 bytes without tab-width
ambiguity remain bytes; message transcoding is an explicit refusal.

`history.abbreviate` checks the loose/packed object namespace for collisions
through `object.short_name`, which starts at `object.abbrev_start` (den#197).
`history.patch` compares a root against an in-memory empty endpoint with
`diff.changes` and `diff.render`; nonroots use `diff.collect_render`: collect
resolves the changes' diff drivers and `render_known` renders with them.
Neither path reads the index: comparing commits takes attributes from the files
on disk and `info/attributes` alone, as Git does. Both paths use
`diff.configured` defaults. They never invoke `diff.run` or `index.write_tree`.
`diff.resolve` remains a compatibility adapter to the shared revision evaluator.
Show handles loose/packed commits, blobs, raw tree entries, annotated tags and
literal `REV:path` through that same owned syntax tree and evaluator.

`tools/check-history` is mandatory: native/release command stdout, stderr,
status and complete file-byte/mode state; an independent importing package;
bounded pretty and raw-walk actual-checked programs. Captures include negative
scope rows separately from exact comparisons. A foreign index lock and dirty
worktree are present throughout. The two named hunk witnesses and capture-bound
binary representation policy remain unchanged and are not history parity.

Remaining M2 surfaces: show revision limiting, history
path simplification, graph/topological order, custom pretty formats beyond
den#75's placeholders,
relative/human dates and non-UTC local zones. ASCII tab rendering is supported;
non-ASCII prefixes before tabs require a future display-width surface. Revision grammar is shared below; these remaining display/path limits do not
complete M2 merely because the bounded history matrix passes.

## Refs and branch transitions (den#20)

`refs.update` and `refs.set_head` (detached) secure the new value before taking
their lock, unless the ref or HEAD names it already; `commit.publish_ref` does
the same before `HEAD.lock`. Their twins `update_secured`, `set_head_secured`
and `publish_secured` sync nothing, for a value the caller wrote in the command
or read from a den-published record.

`refs.Packed {name, id, peeled}` owns a full ref name, the actual target OID and
zero or one peeled OID. Peeling metadata does not replace an annotated tag's
OID. `parse_packed` checks names, IDs, duplicate records and peeling placement;
`packed_bytes(records, traits)` emits only caller-proven peeling traits. Deletion
carries the source file's traits rather than inventing `fully-peeled`.

`read(repo, full_name)` resolves HEAD or full symbolic/loose/packed refs, with
loose precedence and a sixteen-link bound. `optional` returns an empty list only
for absence; malformed and inaccessible refs are not unborn refs. `list(repo,
prefix)` merges the namespaces and sorts by refname, parsing the packed file
once. Parsing/writing caps packed data at 16 MiB and 100,000 records; listing
caps entries and visited loose nodes at 4,096. The independent client exercises
1,002 heads and an explicit over-limit input.

`update(repo, name, expected, after, identity, message, force_log)` is a direct
ref CAS: empty `expected` requires absence, empty `after` deletes. The caller
validates referenced objects. Exclusive ref locks are owned until publication
or abort. Deletion acquires `packed-refs.lock` even when no packed file exists.
`set_head` compares exact prior HEAD text under HEAD.lock. `rename_ref` holds
old/new ref locks and, for the current branch, HEAD.lock; it retains the source
reflog. These operations do not promise an atomic multi-file transaction.

`log_line` constructs owned raw reflog bytes. A same-OID direct update omits its
log; an attached reset still appends HEAD's record. A current-branch rename has
two HEAD records, old-to-zero and zero-to-old, while its branch log has one
old-to-old record. Tag reflogs describe the original target, first physical
commit-message line, and UTC committer date. These distinctions have separate
black-box captures; they are not inferred from human log subjects.

`worktree.transition(ctx, mut index, target, mode)` accepts owned flattened
target leaves and switch/hard/mixed modes. Its caller holds the index transaction
and publishes it explicitly. It validates target blobs, preserves compatible
local changes, refuses destructive ordinary switches, and reuses worktree file
installation and index-entry APIs. Mixed reset invalidates affected TREE paths;
hard reset and clean checkout rebuild TREE in memory. It never calls
`index.write_tree`, writes a history object, or forks the rename/diff scorer.

`refcmd` supplies branch/tag/switch/checkout/reset command edges and shares
commit identity/date and object/tag writers. `commit.environment_identity` is
now public for that reuse. Reset publishes index/worktree changes before ref
updates; a foreign ref lock can therefore leave those earlier changes visible.
ORIG_HEAD is reset's responsibility, never commit's. AUTO_MERGE cleanup has two
measured attempts, and its failures can be diagnostics on a successful command.

Revision inputs share `revsyntax` and `revision`, including required pseudorefs,
ordered ancestry/peels, literal tree paths and numeric/previous-checkout selectors.
Single-object consumers reject set operands by name. Tracking configuration
(beyond an existing upstream, which checkout, switch and reset accept since den#77),
list glob patterns, orphan branches,
overlapping rename paths, merge-mode checkout, tag editors/signing/stdin and
reflog management commands remain outside the bounded surface. Tree transitions
refuse unmerged/flagged indices; a gitlink transitions as its directory without
entering the submodule (den#77); checkout during an in-progress
operation is a named refusal. Switch and soft reset have measured in-progress
safety errors. None of these limits completes M2 or the remaining M3 rows.

`tools/check-refs` is mandatory in the full gate, with native/release complete
command/state captures, an independent importing package, and refs/reflog
actual-checked units. Exact comparisons and named unsupported captures are
separate. It uses the inherited six-word stat proof, not an index exclusion.
The original oracle build failed at the non-CI mount `/work`; the identical
image at `/work/den` reproduced the existing binary pin. The default build path
is therefore part of the reproducible input contract.

## Merge boundaries (den#22)

`mergebase.Node {id, parents}` is an owned, caller-validated commit DAG.
`ancestor(nodes, older, newer, cap)` checks reachability; `bases(nodes, left,
right, cap)` returns every best common ancestor in input-node order. Both tips
are traversed without timestamp pruning. Since common ancestry is parent-closed,
a single edge sweep removes dominated common nodes. Missing nodes, duplicate
IDs and the explicit cap are errors. The cap is at most 100,000 nodes.
`mergetree.bases(repo, left, right)` adapts the owned object walker; it
never reads or writes the index. The command refuses multiple criss-cross bases
rather than choosing one: recursive virtual-base merging is still open.

`mergefile.merge(base, ours, theirs, ours_label, base_label, theirs_label,
style)` returns owned `{data, conflicts}`; `merge_markers(..., style, size)` is
the same engine with a marker width of 1 to 1,024 (`merge` uses 7), and
`merge_with(base, ours, theirs, bl, ol, tl, oe, te, ..., style, size)` the same
again over line tables and scripts its caller built (a true merge builds them
once). It reuses `difftext.edits`, preserves
raw bytes and final-newline behavior, and renders merge/diff3/zdiff3 markers.
Labels are single physical lines. Invalid options, binary conflicts and inherited
file/edit bounds are distinct errors. The default-style nearby-conflict joining
rule was measured against `git merge-file`, not copied from an implementation.
The independent file client compares 1,521 input/style combinations per native
tier; the independent graph client compares 84 complete base sets and repository
immutability. Three actual-checked programs cover graph, text and REUC.

`mergetree.files` collects owned regular-file endpoints, capped at
1,000,000,000 bytes per blob and 128 MiB per endpoint; `mergetree.compared`
reads only the bodies that differ between its trees, as merge, cherry-pick and
rebase take them. `mergetree.compared_leaves` finds those by following the lists
side by side when each is in strictly increasing path order, and by a binary
search of each list otherwise; `compared_leaves_counted` also counts both kinds
of work (`LeafWork`). `mergetree.compared_indexed` also reports whether the
index's TREE record is what its entries build (`worktree.index_trees_proven`);
`worktree.ReplayPass` carries that to the transition, the pick's own check and
the commit. `mergetree.plan` returns files, higher stages,
ordered diagnostics and conflict paths without publication; `Plan.supplied`
marks the files whose bytes the content merge made, the only blobs a merge,
cherry-pick, revert or stash apply writes.
`plan_with_policy(ctx, value, ...)` resolves merge attributes only for a path that
needs a content merge: `-merge`, `binary` and the built-in `binary` driver keep
ours with stages recorded, `conflict-marker-size` sets the width (over 1,024
refuses only when markers are needed), and a configured driver or the built-in
`union` refuses by name. Unconfigured names and `text` are the default merge. It uses the existing
`diff.changes`/rename scorer to detect rename topology, which currently refuses.
Repeated base-line hashes and multiple edits per changed side also refuse:
`ort` defaults to histogram, not the file API's Myers algorithm. Other named
limits are modify/delete and binary conflicts, nonregular entries, annotated-tag
messages, unborn merge and dirty/staged true-merge recovery. Fast-forward safety
and clean regular-file merges remain supported, not approximated fallbacks.

`worktree.merge_check` previews safety without writing objects/index/worktree;
`transition(..., "merge")` installs under the caller's index lock. A
fast-forward scans the work tree once: `merge_check_scan` makes merge_check's
checks and returns the snapshot they read, and `transition_scanned` makes the
same checks again from it before any write; nothing is written between them,
and a fast-forward assembles no trees (its target's are stored already).
`abort_merge` restores unmerged paths from HEAD, preserves unchanged entries and
dirty paths, and checks stage-zero stat identity before replacing such a path.
`commit.refresh_index` exposes the existing content-equal-only refresh policy.
`commit.run_revert` supplies the measured direct no-editor revert publication:
a nonempty revert preserves COMMIT_EDITMSG, and AUTO_MERGE remains after success.
Ordinary `commit` now consumes MERGE_HEAD parents and resolved REVERT_HEAD state.

The command matrix contains 132 exact complete-state rows and 12 separate named
not-yet captures per native tier. It measures ORIG_HEAD before fast-forward
publication, MERGE_HEAD/MERGE_MSG/MERGE_MODE, AUTO_MERGE, SQUASH_MSG, REVERT_HEAD,
ref-lock failure after index publication, packed/detached inputs, root revert,
conflict resolution/REUC and abort. A named refusal is checked for immutable
state; it is never counted as oracle parity. The index comparison retains the
six-word per-file proof. Dirty true merges remain named because the oracle's
internal recovery commits and transient stat writes are additional observable
state, not permission to ignore those files. The full gate runs `check-merge`.

M2's combined merge show/editor/history limits and the two hunk witnesses/eight
contexts plus 96 binary representations are unchanged. Revert sequences and
mainline selection and the recursive/rename/alignment limits above remain
follow-on work; a green bounded merge matrix does not complete M3.

## Replay and durable progress (den#24)

`sequencer.Step {name, subject}` owns a lowercase full/prefix SHA-1 name and a
single physical subject line. `parse(data)` accepts pick records and comments;
other commands, malformed names, NUL/CR, invalid UTF-8, data above 16 MiB and
more than 100,000 records are errors. `render(steps)` validates and returns owned
LF-terminated records. Neither API reads repositories or executes instructions.
`empty_action(originally_empty, allow_empty, policy)` distinguishes initially
empty commits from changes made redundant at the destination.

`line_sum(data)` returns a wrapping-u64 sum of whitespace-normalized line
checksums, bounded at 16 MiB. Equal net changes are only *possible* upstream
patch equivalence. Default rebase refuses such a match; collisions and ignored
path/order information can cause additional refusals, never dropped commits.
This is not Git's patch-id algorithm. Explicit `--reapply-cherry-picks` bypasses
that preselection guard; the tree merge and empty-result policies still apply.

The refcmd replay controller uses owned `walk.Commit`, `mergetree.plan`, index
transactions, `worktree.transition`/`abort_merge`, refs and commit publication.
It never uses `index.write_tree` for history reads, forks the rename scorer or
invokes Git. Selected commit data is bounded at 128 MiB. Applied steps reclaim
scratch between commits; later unsupported trees retain earlier published
commits and progress rather than claiming whole-sequence rollback.

Single cherry-picks use CHERRY_PICK_HEAD/MERGE_MSG/AUTO_MERGE. Explicit lists add
sequencer/head, todo, abort-safety and options. Rebase uses rebase-merge/head-name,
onto, orig-head, todo/backup, done, end/msgnum, author-script, stopped-sha,
message, patch and rewritten-list as measured. The author-script file is inert
data. Unknown state files and unsupported todo commands are refused. State
metadata writes use exclusive locks, sync, rename and directory sync; this is not an
atomic transaction spanning worktree, index, objects, reflogs and refs.

Automatic picks preserve original author/date while resolving the current
committer. Direct versus ordinary commit completion have distinct reflog and
COMMIT_EDITMSG/AUTO_MERGE lifecycles. The ordinary commit edge consumes resolved
CHERRY_PICK_HEAD and preserves author provenance. Rebase skip/abort restores
hard, unlike cherry-pick's merge-style reset. HEAD-lock failures can leave the
new index/worktree visible; initial and recovery failure phases are compared.

`tools/check-replay` is mandatory. Per native/release tier it measures 96 exact
complete-state scenarios, 20 separately named scope captures, and 136 independent
importing-client checks. One bounded actual-checked program covers records,
empty policy and the conservative checksum. Each intermediate process result is
compared in multi-step scenarios; no repository file or index is excluded.

Named limits include editor-dependent staged rebase continuation (explicitly
commit the resolution first, then continue), dirty cherry-pick recovery and
AUTO_MERGE-lock transient stat history, possible upstream equivalence, foreign
or changed operation state, non-default replay configuration, apply/interactive
backends, real merge replay, branch/upstream inference and a separate branch
operand. The inherited repeated-line/multi-hunk, rename, nonregular, binary and
modify/delete boundaries remain; recursive true-merge bases and dirty true-merge
recovery are not closed by this lane. Replay uses the shared single-object
revision evaluator; replay range selection remains a named refusal.
M2 editor/combined-show/history limits and all diff exceptions remain open.

## Shared revision grammar (den#28)

`revsyntax` is pure and repository-independent. `Expression {kind, left, right}`
owns its atoms. Each `Atom {source, base, selector, steps, has_path, path}` owns
its original revision spelling, ordered operations and literal raw path bytes.
`parse(str)` adapts argv; `parse_bytes(List[byte])` also accepts non-UTF-8 bytes
in the path after the colon. Nothing after that colon is reparsed as a suffix
or range. The grammar is:

```text
expression = atom | "^" atom | [atom] ".." [atom] | [atom] "..." [atom]
atom       = (name [selector] | selector) suffix* [":" raw-path]
selector   = "@{" uint "}" | "@{-" positive-uint "}"
           | "@{upstream}" | "@{u}" | "@{push}"
suffix     = "^" [uint] | "~" [uint]
           | "^{" ("" | "commit" | "tree" | "tag" | "object") "}"
name       = object-id-or-prefix | ref-spelling | "@"
```

Omitted dotted endpoints mean HEAD; `@` is HEAD. A bare `..` is parsed as a
range by the pure parser, but the porcelain command's documented revision/path
edge treats that exact spelling as the parent directory and reports the measured
outside-repository diagnostic. `upstream`/`u`/`push` are recognized but refused
by name because tracking is not implemented. Date selectors, message searches,
index expressions, parent-set shorthands and ref-glob option families remain
explicitly unstaged. Literal relative tree paths (`.`/`..` components) also refuse.

`revision.evaluate(repo, atom, mut warnings)` returns owned
`Resolved {id, reference, detached}` without printing or writing.
`evaluate_typed(..., preference, mut warnings)` adds the consumer's required
object kind when resolving an ambiguous object prefix. Explicit ancestry/peel
suffixes supply their own kind requirement. A unique commit-ish candidate can
therefore satisfy `log PREFIX` while `cat-file -t PREFIX` still reports a
commit/blob collision. The selected tag's original OID is retained until a peel
is actually requested. Untyped ambiguity hints include author/tagger dates,
first-paragraph commit subjects or tag names, with type-prioritized ordering.
The lossless `object.subject` boundary is also reused by `commit.subject`.

Ref lookup follows the documented order: `$GIT_DIR/name`, `refs/name`,
`refs/tags/name`, `refs/heads/name`, `refs/remotes/name`, then
`refs/remotes/name/HEAD`; multiple matches warn rather than silently guessing
or rejecting every ambiguous ref. Loose/packed identity lookup stays beneath
that layer. Required pseudorefs read their first OID record. HEAD provenance
is a separate `Provenance {reference, detached, unborn}` result: unborn is never
represented by a fabricated zero OID. Numeric reflogs distinguish HEAD from
current-branch logs; previous checkout reads only HEAD checkout records and
retains branch spelling for switch/checkout.

`revision.resolve`/`resolve_typed` and `resolve_atom`/`resolve_atom_typed` are
command adapters that print pending diagnostics even on failure.
`diff.resolve` is only a compatibility wrapper, not a second parser.
`revset.expand` constructs positive tips and a full-parent exclusion set;
`revset.collect` applies exclusions before count/skip and delegates ordering to
`walk`. Three-dot selection excludes all common ancestors. `revset.endpoints`
is the distinct diff interpretation, requiring one best base for three-dot.

| Consumer | Objects and selectors | Commit sets |
|---|---|---|
| log | Shared atoms; commit-ish prefix preference | Multiple inclusions, `^REV`, two-/three-dot; count/skip after exclusion |
| show | Each explicit operand is one shared atom, including literal paths | Named refusal; show limiting remains separate (combined merge display: den#64) |
| diff CLI | Shared atoms; normalized endpoint pairs | Standalone dotted endpoints only; mixed range operands and multiple bases refuse |
| branch/tag/reset/switch/branch checkout | Shared single-object resolution; previous-checkout branch spelling where applicable | Named refusal; switch's branch-only mode retains its branch restriction |
| restore --source | Shared tree-ish atom | Named refusal; explicit path operands remain the worktree layer |
| merge/revert/cherry-pick/rebase | Shared single-object resolution; cherry-pick retains explicit lists | Named refusal; all inherited merge/replay scope limits stand |
| cat-file/commit-tree/mktag | Shared object expressions, with their existing kind checks | Named refusal |

Parser inputs cap at 4,096 bytes, suffixes at 256, numeric selectors/counts at
10,000 and actual ancestry steps at 10,000 per atom. Each peel visits at most
64 objects; paths cap at 256 components. Suffix/path evaluation, candidate
filtering and hint rendering each charge a separate 128-MiB body budget with
16-MiB individual bodies. Ambiguity diagnostics
bound prefix exploration at 65,536 nodes and 256 identities. Commit-set argument
lists cap at 256 and each inherited walk at 10,000 commits/128 MiB. These are
payload/operation bounds, not a whole-command peak-RSS or streaming claim.
Public AST sizes, step kinds and counts are validated before evaluation indexes
steps or reads repository objects.

`tools/check-revision` is mandatory: per native/release tier, 183 exact command
rows plus 49 importing-client checks on each of the loose and packed fixtures,
with eight separate named scope rows each. Client checks cover raw byte paths,
attached/detached/unborn provenance, malformed public ASTs and exact parser cap
boundaries. A bounded pure parser program has actual-checked `exit(0)`.
Foreign index locks and dirty files stay present and immutable in read matrices.
Expanded refs (632 exact / 17 named), merge (132 / 12) and replay (96 / 20)
matrices run on both native tiers and again over packed fixture copies. No history
read calls `index.write_tree`; no new production subprocess dependency exists.

den#69: `reflog` resolves `@{upstream}`/`@{u}` (any case) through
`upstream_of`: the current or named branch's `branch.<b>.remote` and `.merge`
mapped by `tracking_reference`, or the merge ref itself for remote `.`, with
Git's refusals (`no upstream configured for branch`, `HEAD does not point to a
branch`, `no such branch`, `not stored as a remote-tracking branch`) and a gone
upstream as not found. `short_name` is `tracking_name` made public. `revparse`
(the root package) is `rev-parse`'s command edge over `revision.evaluate`;
`repository.discover` honours `GIT_CEILING_DIRECTORIES`.

## Identities as Git reads them (den#75)

An author, committer or tagger line is kept as its stored bytes and split the
way the pinned Git's readers split it, never re-spelled; reading an object
never changes its bytes or its id.

- `commit_format.raw_identity(bytes) -> RawIdentity` is total: `split` when a
  `<` and a later `>` exist; `name` (before the first `<`, trailing whitespace
  dropped) and `email` (to the next `>`); `dated` when, after the last `>`,
  whitespace, digits, whitespace and a sign follow; `stamp` (the digits as
  stored), `seconds_text` (their unsigned 64-bit value, saturated), `fits` and
  `seconds` (at most 9223372036854775807), `zone_text` (the sign and its
  digits as stored) and `zone` (their signed value).
- `commit_format.identity_problem(bytes) -> (id, text)` is `git fsck`'s
  verdict at the default severities: one of the ten author/committer message
  ids with Git's text, or `("", "")`.
- `commit_format.shown_date(seconds, zone, style)` shows a date as Git does
  for every `--date` style den takes: zone values outside the clock (`+0099`,
  `+12345`), years past 9999, Git's epoch fallback for a year its C calendar
  cannot hold, 32-bit year wrap, and the fatal line for a local time before
  the epoch. `zone_shown` and `zone_seconds` are its zone rules.
- `commit_format.ident_clean` is Git's cleanup when writing: `<`, `>` and LF
  removed, then whitespace and `, : ; " \ '` trimmed from both ends; an empty
  email is written as `<>`.
- `packcmd.links` validates no identity: clone, fetch, push, `upload-pack` and
  `receive-pack` take every identity Git takes with its defaults
  (`transfer.fsckObjects` false). The tree-path and tag-name checks stay.
  `packcmd.identity_diagnostic` is `fsck`'s line for an object; `fsck` prints
  them in Git's order (loose objects by object directory, then one pack in
  pack order) and refuses by name the orders it has not measured (two in one
  object directory, both loose and packed, more than one pack, beside other
  diagnostics).
- `wiregit.object_checks(config, side)` refuses by name a configuration that
  asks for Git's object checks (`fetch.fsckObjects` or
  `receive.fsckObjects`, else `transfer.fsckObjects`, true): den does not run
  Git's full check set, so it never claims to.
- `pretty.person`, `pretty.identity_time` and `pretty.shown` give log, show
  and tags their `Author:`/`Commit:`/`Tagger:` text and dates; a line Git
  cannot split prints no lines. `pretty.user_format` is the user format
  engine: `%H %h %T %t %P %p %s %b %B %n %%`, literal text, and `%an %ae %al
  %aN %aE %aL %ad %aD %at %ai %aI %as` with their `%c` forms, including Git's
  placeholders that print themselves when a line or its date cannot be read;
  every other placeholder, and `%ar %ah %cr %ch`, is refused by name.
- `blame.render_checked` returns the bytes Git writes before a fatal date line
  and the line; `(unknown)` for a line Git cannot split; porcelain times and
  zones as stored; the display width of a name that is not UTF-8 is its bytes.
- `commit.kept_bytes` keeps a picked or replayed author's stored bytes
  (repairing bytes that are not UTF-8, with Git's warning); amend re-reads the
  author as Git does; `commit.empty_name_check` is Git's refusal of an empty
  or disallowed name.
- `revset.collect` with a count and no exclusion stops `walk.collect` after the
  count plus the skip: the walk's order does not depend on how far it goes, so
  `log -1 5f453914` on a clone of i3 reads one commit, not its 6,060
  ancestors.

`tools/identity-test.py` (in `tools/check-commit`, both tiers) holds every
row to the pinned Git byte for byte: read, format, fsck, wire, replay and
write families over the shapes in its table, with the named refusals listed in
its `REFUSED`. `tools/identity-census.py` runs the checker, a bare clone and
the readers over real histories. The live row `http-live-identity` clones
`https://github.com/i3/i3.git`.

