# Changes

## Unreleased

### compressed objects are read through a table

- Compressed objects were decoded one bit at a time. They are now decoded through
  two-level lookup tables over a bit buffer, with reusable table scratch and
  unchanged stream checks, diagnostics, and written bytes.

### add and commit do less

- `add` read and compressed with every file of the work tree in memory, changed or
  not. It now leaves a file unread whose entry in the index describes it, as Git
  does, and reads, hashes and writes each changed file in its own turn.
- A file that cannot be read ends `add` in Git's words. What was added before it is
  in the object store and the index is as it was, as with Git.
- `add`, `commit` and `write-tree` read and write the index a window at a time, and
  a commit describes itself from the directories it changes.
- A loose object is searched for matches less hard than before. It is up to a sixth
  larger, about the size Git gives it; packs are what they were.

### Commits and tags of any length cross the wire

- `push`, `fetch`, `clone` and the serving side stopped at a commit or tag of 16 MiB
  (den#241). They now take one as long as any other object, 536,870,912 bytes, and a
  refusal past that gives the number.
- `push` no longer says "fetch first" when the other side's commit is here and only
  too long for den to have read.
- Receiving a thin pack, as Git's client sends one, held up to seventeen copies of a
  long message. It holds up to seven.

### Configuration, messages and reflogs of any size

- den stopped at a configuration file of 1 MiB, a commit, tag or merge message of
  16 MiB, and a reflog of 16 MiB or 100,000 records, and `HEAD@{n}` at 10,000
  (den#241). None of these bounds is left. Commits and tags are read up to the
  1,000,000,000 bytes of any other object, but by `log` and `show`, which still stop
  at a commit of 16 MiB.
- A commit is read back after it is written, as before, but without more copies of its
  message: a 17 MB one took nine copies and takes about six.
- An object stored in 64 KiB or less that is itself over 1 MiB is read in one buffer.
  Reading one of 17 MB held five copies of it.
- `merge` joins `-m` and `-F` in the order they are given. It dropped an `-m` that
  came before an `-F`, and the merge was committed without it.
- A merge that stops leaves the message in MERGE_MSG as it was given, as Git does;
  den left it cleaned. It is cleaned when it is committed, as before.
- `merge -F` and `commit --amend` no longer hold twelve copies of a long message.

### Receiving a large file takes time by its size

- While a pushed pack arrived, den looked after every piece whether it was whole, and
  each time inflated the file it was in again from its first byte. A file of four
  times the size took twelve times as long. den now goes on from where it stopped.

### serving a few new commits no longer walks the whole history

- For every fetch, den listed all that the client has, back to its first commit,
  before it looked at what is new. It now walks from both sides to where the two
  histories meet, as its push does, and opens only the trees there.
- An object that is missing here from what the client has no longer stops the fetch.

### push and serve no longer read the files they send

- To count what a push or a served fetch sends, den read every file whole, for its
  type alone (den#532). It now takes the type from where the file is stored. Files
  in a pack are not read at all; a loose one is read once, when its entry is made.
- Damage in a file is therefore found while the pack is made and no longer while
  objects are counted. The words are the same, and nothing has been sent by then.

### push and serve copy what lies in a pack

- What lies in a local pack was unpacked, checked, searched for deltas and
  deflated again for every push and every fetch den serves (den#532). It is now
  copied as it lies there, deltas too, once its CRC-32 is the one the pack's index
  holds. A delta is copied when its base is sent as well.
- A copied entry is not inflated. An index made for the wrong content is found by
  `den fsck`, and by the receiver, which refuses the pack; Git does the same.
- The pack that arrives is another one than before when objects come from a pack:
  the deltas are those the repository has.

### An edit made as the index was written is no longer lost from sight

- A file edited in the same second in which the index was written, without a change
  of its size, looks unchanged; it is known by the index being no younger than the
  file. Then `rm`, `mv`, `add` of another file, `restore`, `checkout`, `reset`,
  `merge`, `cherry-pick`, `revert`, `rebase`, `pull`, `stash` and others wrote the
  index again, and `status` no longer listed the edit, `commit -a` left it out, and
  a later `checkout` could overwrite it (den#556). Whoever writes the index now
  reads each such file, and marks the entry of a changed one to be read again.
- An index written by an earlier den may hide such an edit still. The file on the
  disk has it. `den ls-files -z | xargs -0 touch -c` makes every file be read
  again, and `den status` then lists it.
- `write-tree` had the same fault. It also wrote the index anew when it had every
  tree already; it leaves it alone then, as Git does.

### push sends the deltas its server takes

- A server says in its offer whether a delta may name its base by its place in the
  pack (`ofs-delta`). den left the word out of its request when a server had not
  offered it, and sent such deltas all the same. Each delta now names its base by
  the base's name there, as Git's do.

### Reuse index and tree work during cherry-pick, revert and merge

- Cherry-pick, revert and merge reuse more of the trees and index entries they have already checked. If an index file no longer holds the expected bytes, den reads it again before relying on those records.

### Reduce work when reading the index and comparing two trees

- Index reads check entries as they decode them and verify cache-tree records without copying their nodes. Comparing two revisions reuses the objects already loaded for each endpoint.

### mv of many files searches the index instead of walking through it

- `mv` went through every index entry twice for each file named, and compared every
  move with every other (den#529): 50,000 files among 120,000 took 14 times Git's
  time. It now finds a file's entry, or a directory's, by search.
- Two files that would get the same name are refused in Git's words, "multiple
  sources for the same target".

### restore and checkout refuse before they change anything

- `restore --source=HEAD~ z`, with `z` a file then and a directory now, removed the
  tracked files in `z` and then refused, because an untracked file was in there
  too. Unstaged edits went with them (den#510). `checkout HEAD~ -- a z` wrote `a`
  over its edits before it refused `z`. den now looks at every path of the command
  before the first change.
- The refusal names what is in the way. Git deletes an untracked or ignored file
  there without a word, and its content is stored nowhere: den keeps it and
  refuses, on purpose.
- A path below what is a file now is refused in words, where it was `fatal: io`.

### mv looks at every file before the first rename

- `mv k z`, with a tracked file of `k` gone from the disk or not readable, renamed
  `k` and then failed with `fatal: not a git repository` or `fatal: denied`, with the
  index still naming `k`. A missing file is now refused first, in Git's words, and
  nothing moves; with `-k` the others move. A file that cannot be read moves, as in
  Git. No content was lost.

### mv and add leave an index that can be committed when a path changes its kind

- `mv a sub`, with `sub` a submodule, `mv k gone`, with `gone` a tracked file that
  was deleted, and `add w/new`, with `w` a tracked file that is now a directory,
  left both names in the index, `w` and `w/new` (den#498). No tree can hold both:
  the next `commit` failed until one was removed by hand. The entry whose place is
  taken now leaves the index, as in Git. No file was lost before.

### A path that ends in a slash no longer overwrites a file

- `checkout -- d/` and `restore d/`, with `d` a plain file, overwrote its unstaged
  edit and exited 0; `rm d/` removed it and `add d/` staged it (den#496). den
  dropped the slash as it read the path. A slash at the end asks for a directory,
  so a file or a symbolic link of that name is no match: den now refuses in Git's
  words and changes nothing, not the other paths given either. `d//`, `./d/`,
  `d/.` and `d/x/..` are the same request.
- `mv -f a d/` overwrote the file `d`, untracked files too, and `mv a none/` made a
  file named `none`. Both are refused: the destination directory does not exist.
  `mv d/ e` still moves the file `d`, and `mv k none/` the directory `k`, as in Git.
- `status`, `diff` and `ls-files` list nothing for `d/`, in `diff` with pathspec
  magic too. `sub/` still names a submodule.
- `add` refuses a path beyond a symbolic link, and says that a path below a file
  matches nothing where it said `fatal: io`. A path that matches nothing is named
  before one that is ignored.
- `mv` refuses before it moves anything where the index holds a file and the disk a
  directory, or the reverse; it moved the file and then failed.
- Messages name a path as it was written, not as den read it.

### A staged edit the index's cache tree hides is no longer overwritten

- An index whose cache tree (its `TREE` extension) names HEAD's trees over an
  entry with a staged change made `merge`, `cherry-pick`, `revert` and `switch`
  replace that change with no message (den#465). No den or Git command is known
  to write such an index; another program that changes entries and copies the
  extension could.
- Before a merge or a switch replaces a path because the index calls it
  unchanged, den now proves it: it builds the trees of the directories above
  that path from the index and compares their hashes with the names the cache
  tree gives, up to HEAD's tree. That reads no object. What it cannot prove, den
  looks up in HEAD's trees. When HEAD differs, den reads HEAD's tree whole and
  decides again: the change stays staged, or the command refuses and names the
  file.
- `cherry-pick` and `revert` refuse, say why, and drop the false extension, so
  `status` then lists the change. Git completes both where the change is in
  another file; den's commit would have included it. The difference is recorded
  in `tests/review/hidden-edit.json`.
- `rm` refuses to remove such a file, as it refuses any staged change. `rebase`
  refuses before it starts, where it used to stop part way.

### rm changes the index once and looks only at its own files

- `rm` rebuilt the whole index for each file it removed, so its peak memory grew
  with files times paths (den#472). It now changes the index once.
- `rm` looks only at the files it is given. It scanned the whole work tree first,
  and refused where another part of it held an unsupported `.gitattributes`, a
  directory it may not read, or a tracked path that is now a fifo. Git does not.
- `rm` names the files it removes, or refuses, in the index's order, as Git
  does. It used the order of its arguments.

### status and diff look only at the paths they are given

- `status` applies its paths first, as Git does. A file moved in or out of them
  is an addition or a removal, not half of a rename, and an untracked file named
  by its path is listed, not the directory above it. Only the entries named are
  refreshed in the index.
- `status` and `diff` given paths no longer look at the rest of the work tree,
  or refuse for what is there. `diff` refreshes the index only where a file it
  compared differs by its stat alone.

### restore, checkout and diff read only a path's own directories of a tree

- `restore --staged`, `restore --source`, `checkout <tree-ish> -- <path>`, and
  `diff` against a commit read the whole tree before applying their paths. They
  now read the directories above and below the paths, and no longer stop for a
  damaged or missing tree elsewhere.
- `checkout <tree-ish> -- <path>` refuses a path the tree does not have, as Git
  does, and changes nothing. It left out such a path and did the rest. It and
  `restore` name every path that matches nothing, not the first alone.

### mv changes the index once, and refuses a file with its own directory

- `mv` rebuilt the whole index twice for each file it moved, so its peak memory
  grew with files times moves. It now changes the index once.
- `mv` of a file and a directory above it in one command refuses before it moves
  anything, as Git does. It could move both and leave the index as it was.

### rm, mv, restore and checkout of a path build the index once

- Each built the whole index and its checksum twice: once only to check it, and
  threw those bytes away. They now build it once, to write it.
- `worktree.remove_paths`, `restore_paths` and `plan_moves` still refuse a broken
  index from a caller, with the same errors and before they touch the disk. New:
  `index.check`, which makes `index.serialize`'s checks without its bytes.

### Comparing commits takes no attributes from the index

- `diff A B`, `log -p`, `log --stat`, `show` and `stash show` used a
  `.gitattributes` that was staged but deleted on disk. Git does not: these
  commands look at the files on disk and at `info/attributes`. A text file could
  read as binary. `diff`, `diff --cached`, `diff <commit>` and the summary of
  `commit` still use the index, as Git does.
- They no longer read the index at all, so an index that is damaged or may not
  be read no longer stops them.

### Local dates in log and show use the local zone

- With `TZ` unset, `log` and `show` printed `--date=local`, the `-local` styles
  and `log.date=local` in UTC, whatever the machine's zone. They now use
  `/etc/localtime`, as Git does and as `commit` already did.
- With `TZ` set to a zone other than UTC they stopped with "not yet
  implemented". They now show that zone, with the offset in force at each date.
- A local time before 1970 is printed, not fatal, as in Git.

### commit and tag refuse dates from 2100 on, as Git does

- They recorded a date of 2100 or later, and the last dates a commit can hold
  crashed them. Git calls these `invalid date format`; so does den now. Seconds
  given with a zone, `@N +HHMM`, have no such limit in either.
- `--date` with some of these dates is read by Git as another date, most often
  one of the current year. den refuses them.

### The gate checks its own markers first

- 35 tools count den's work in a copy of the source, which they mark by finding
  places in its text. When the source moves on, such a marker can stop the gate
  hours in, or find nothing and count wrongly. `tools/markers-test.py` runs each of
  them alone, in seconds and before anything is built, and holds what it inserts,
  and into which function, to `tests/markers.json`. After an intended change,
  `--record` writes that file anew, to be read in review.

### Warm status is held to the bytes it keeps

- `tools/status-faults-test.py` failed or passed one den binary by the host it ran
  on: 417 page faults on one, 413 on another, with 415 allowed (den#540). It now
  counts the bytes status holds, from outside, at the C library's allocator
  (`tools/status-window.c`), and allows 1,160,888 on both tiers. One 64 KiB chunk
  kept to the end is over that. The page faults are a report without a bound.

### Warm status is held to fewer page faults

- `tools/status-faults-test.py` allowed 448 and 422 page faults, set when den
  allocated more, so one 64 KiB chunk kept to the end of `status` could go
  unseen. It now allows 415 and 365, and refuses a page size other than 4 KiB.
  A rise of less than one chunk still passes.

### A stopped live clone says what den was doing

- A live clone of den's own repository used its whole 1,800 s once, and the row
  kept nothing that told a slow network from a den that had stopped reading.
  Before `tools/http-live-test.py` stops a den clone it now prints `WHY` lines:
  the growth in each minute, the sockets' receive queues, the TCP counters that
  moved, each thread's state, and a stack when `eu-stack` or `gdb` is there. The
  last line names `network slow`, `den not reading` or `unknown`, with its
  numbers, and the row's failure repeats the name. No verdict changes.
- `tools/http-live-stall-test.py` holds two of the names: a server that sends
  the second half of the pack slowly, and den made to sleep before each read of
  a socket (`tools/slow-reader.c`).

### A remote that sends an answer a byte at a time no longer holds den for ever

- den waits at most 30 seconds (`DEN_STALL_SECONDS`) for a read, but the wait
  began again with every byte. A remote that sent a header, a chunk's size line, a
  progress packet or its TLS handshake one byte at a time, or TLS records that
  carry nothing, held a clone for as long as it liked. Each such part must now be
  whole within the bound of its first byte; else den ends with `fatal: the remote
  sent part of its answer and not the rest for 30 seconds`, exit 128.
- Pack data has no such limit: a slow clone may still take hours, also when one
  packet of the pack takes longer than the bound.
- `tools/http-progress-test.py` holds ten such answers, and three slow ones that
  must still clone as Git does.

### A connection the server closed between two requests is opened again

- A clone or fetch over HTTP failed with `den: wire: truncated` when the server
  closed the kept connection after an answer (#503). den now connects once more
  and asks again when not one byte of the answer has come, as Git does.
- It never does so once an answer has begun, a second time, or for a push. Git
  repeats a push whose connection closed without an answer; den does not.
- `tools/http-reconnect-test.py` counts connections and requests beside Git, over
  HTTP and TLS.

### A connection keeps nothing for the TLS records it has read

- After every TLS record den stored a new copy of the connection's keys and
  counters, 224 bytes that stayed until the connection ended. A server that sends
  small records made den's memory grow with their number, without a bound. den
  now stores the count alone.
- `src/http_records_test.lu` counts the bytes a connection keeps after 1,000 and
  after 10,000 records and wants them equal: 224,880 and 2,240,880 before, 880 and
  880 now.

### A push over HTTPS no longer keeps what it has encrypted

- den sent a request over TLS in records of 16 KiB and kept about 880 KB of working
  memory for each until the command ended (den#516). A push of 20 MB used more than
  1 GB of memory, and a larger one could exhaust the machine. Each record is now
  made in memory of its own, which is freed when it is sent.
- `src/http_records_test.lu` sends a request of 20 records and one of 80 and wants
  the connection to keep the same: 17,604,512 and 70,379,552 bytes before.

### A push leaves out what the remote has

- `push` sent every object the pushed commit reaches, on every push and over every
  transport (den#522): one small commit after a file of 8 MB sent the 8 MB again. It
  now leaves out what the remote's advertised refs reach, as Git does. A ref that is
  not here is passed over, and so is anything of one that is missing here: the push
  is then larger, never short of an object.
- A push to a shallow repository, or to one that borrows its objects from another
  (`clone --shared`), stopped with an error, because den did not know the lines that
  these add to the list of refs. Both work now. To a shallow repository den sends
  everything.
- `tools/push-missing-test.py` compares the exit status, refs and received objects
  with Git's over file, ssh, HTTP and HTTPS.

### A push over HTTP has no size limit

- A push over HTTP or HTTPS whose pack was larger than 140,000,000 bytes stopped with
  `push: limit` before anything was sent (den#516). den held the whole request in
  memory. It now reads the finished pack file as it sends it, in pieces of 64 KiB.
- Before a push of more than 1 MiB den sends an empty one, as Git does. A server that
  wants credentials asks for them then, not after the pack. If it had closed the
  connection while den made the pack, den connects again for the empty push. The push
  itself is still sent once.
- A server that refuses a push before it has read all of it (`413`) is named by its
  answer.
- `tools/push-large-test.py` holds these beside Git.

### A pack is written as it is deflated

- den made each entry of a pack whole in memory, twice, in lists that grew a byte at
  a time and kept every smaller buffer until the entry was written: writing one file
  of 32 MB took 258 MiB beside the file itself (den#530). An entry now goes to the
  pack file a few blocks at a time. The delta window's buffers are reserved for their
  objects, where they too kept what they had outgrown.
- The packs are the same, byte for byte. `tests/pack-digests.json` records the digests
  of ten pushes, and `tools/pack-memory-test.py` holds den to them, on both tiers, and
  the writer to its memory.

### A large packed object is read once

- The same for an entry of a pack that is no delta and above 64 KiB: it was held
  inflated and copied three times on its way to the pack writer. Reading one of 32 MB
  took 105 MiB (den#530). It is now inflated into the one list its reader keeps, its
  CRC, size and identity checked there. A delta's result is copied once less.
- Damage is named as before: 21 broken entries of each kind are compared with
  `tests/packed-refusals.json`, recorded before the change.

### A large loose object is read once

- den held a loose object it read four times over: as the file, inflated in a list
  that grew a byte at a time, without its header, and copied for the caller. Reading
  a file of 32 MB took 192 MiB (den#530). A loose object whose file is above 64 KiB is
  now read and inflated a piece at a time into the one list the caller gets, and its
  identity is checked there.
- Damage is named as before: `tools/pack-memory-test.py` breaks such an object in 25
  ways and compares with `tests/loose-refusals.json`, recorded before the change.

### check-progress runs every step after a red one

- `tools/check-progress` stopped at its first failing step, so one red row hid
  every row after it. It now runs them all, ends with a line that counts and
  names the failed ones, and exits 1 if there were any.

### Release archives carry third-party notices

- Release archives carry `THIRD-PARTY-NOTICES`: the licences of the code every program built with wolf contains.

### den syncs only packs by default; core.fsync turns ordered syncing on

- den no longer syncs objects, the index, refs, reflogs or its configuration by
  default. It syncs only the packs it writes (their data, index files and
  `objects/pack`, and `objects/` before a pack replaces loose copies), as Git
  does by default: Git's `core.fsync` default, `committed,-loose-object`,
  hardens packs only. A power cut can then lose recent work, or leave a branch
  pointing at an object that never reached the disk, as with Git's default.
- Setting `core.fsync` to a value that asks for more than packs (`all`,
  `committed`, `added`, `objects`, `loose-object`, `index` or `reference`), or
  to a component name `git-config(1)` does not define, turns on the ordered
  syncing below, unchanged. `core.fsync=none` syncs nothing.
  `core.fsyncObjectFiles=true` asks for ordered syncing. The setting is read
  from den's ordinary configuration, `GIT_CONFIG_COUNT` included.
- Output and exit status do not change: only which syncs are issued.

### den secures what a record names before writing it

- A ref, reflog line, pseudo-ref, index entry or tree, commit or tag object that
  den writes now names only objects that are durably findable: an object a
  command is given by name or finds stored already has its file, its directory
  and `objects/` synced first, before any lock is taken. Until now den did that
  only for the objects it wrote itself, so `tag NAME HASH` (among others) could
  publish a name for an object another process had linked but not yet synced.
  A failed sync stops the command before the record is written.
- What a record den wrote already names is not synced again: a commit adds no
  sync for unchanged directories' trees, and `add` none for a file whose bytes
  its entry names. A tag, branch or detached HEAD made from a hash adds three
  syncs for a loose object, four for a packed one; on macOS each flushes the
  drive.
- A merge, cherry-pick or revert secures the commit it is given before writing
  anything (three syncs for a loose one) and syncs nothing for the files and
  trees it takes whole from HEAD, that commit or their base. They, and
  `stash apply`, now write only the blobs their content merge makes: each file
  taken whole was looked up in the store again as if it were new, and a revert,
  or a stash apply onto a moved HEAD, did that for every file of the tree.
- `fetch`, `clone` and `pull` secure every tip they may publish before any ref
  or `FETCH_HEAD` (one they received by its own publication, the others as one
  set); `push` and `receive-pack` secure the commits
  their refs will name; `prune-packed` and `repack -d` secure the packs before
  the first loose copy goes. The rule covers den's own writes; it promises
  nothing about what another program writes.

### prune-packed makes no sync after removing loose objects

- `prune-packed`, and `repack -d` through it, synced a loose object's fan-out
  directory after removing it, and `objects/` once at the end: one directory
  sync for every file removed. As Git's `prune-packed`, they now make no sync
  after removing loose objects that a pack holds. What the removals rely on
  still comes first: the new pack is written, synced, installed and read back
  in full, and each removal reads its packed copy afresh. A removal lost to a
  power cut leaves the same file, with the same bytes, beside its packed copy,
  and the next `prune-packed` removes it. On macOS, where each directory sync
  flushes the drive, `prune-packed` of 9,092 packed loose objects goes from
  over 36 seconds to about 1.8 (Git: 0.46), and `repack -a -d` of the same
  repository from over 39 seconds to about 5.1.

### full verification rebuilds each object once

- `verify-pack`, `fsck --full` and the validation every installed pack gets
  rebuilt a delta's whole chain from its root whenever a base on it was over
  the 16 KiB a cache slot held, and installation kept no cache at all. They now
  walk each pack from its roots to its deltas, building every object once from
  a base that has already passed its own checks; no unchecked body is ever used.
  Every check, limit and error name is unchanged, and a refused pack names the
  same first fault as before. On a generated pack of edited 150 KB files
  verify-pack goes from 49.9 to about 6.7 seconds of CPU on macOS arm64, and on
  curl's pack from 164 to about 34 seconds, with its peak from 86 to 112 MB
  (Git's is 459 MB).
- `repack -a -d` no longer inspects its new pack a third time to learn which
  loose objects it may remove: prune-packed takes the names the read back has
  just verified. Each removal still reads its packed copy afresh, and
  `prune-packed` on its own still inspects every pack first.

### repack's compressing, counting and copying held to Git's repack

- `tools/check-progress` times three phases of `repack` from its progress
  records and holds each to K times the pinned Git's CPU for its whole
  repack of the same fixture: compressing 9,092 small objects against
  `repack -a -d -n -F` (K 32 at native, 16 at release), and counting
  through 48 packs (5 and 3) and copying a one-pack repository's entries
  (35 and 22) against `repack -a -d -n`. These are den's present distance
  from Git on these fixtures, not targets.
- On macOS the compressing span's K at native is 9. Git's `-F` takes 1.6 to
  6 times its Linux CPU there while den's span is about the same, so the
  row reads 2.6 to 5.7 there, and Linux's 32 would pass the encoder
  regressions it exists to catch (10.8 and 13.7 times Git's CPU on macOS).
  The macOS release tier keeps 16.

### verify-pack and fsck accept entry headers with redundant size bytes

- A pack entry's header may run to more bytes than its size needs, the
  extra bytes adding nothing to the size. `verify-pack` and `fsck --full`
  refused a header of five bytes as "a pack object larger than 16777216
  bytes"; they now accept it, as reading the object always did and as Git
  does, and `verify-pack -v` lists such a pack as Git does. Headers of six
  to nine bytes, which Git also reads, are still refused by every command.

### repack copies stored entries from every pack

- `repack -a` copies entries from all the packs in the repository instead
  of compressing them again:
  each selected entry stored whole, or as a delta of a copied base at
  depth 50 or less, its bytes unchanged. Loose objects and anything that
  cannot be copied are encoded as before. If several packs hold the same
  object, repack copies it once, choosing a shortest available chain.
- A single pack keeps its own name when every entry is copied.
- Each copied entry's CRC is checked as it is read, and repack stops with
  "pack reuse source changed" if the pack or its index changed after the
  start inspected them. The new pack is validated before publication and
  read back after it, as before.

### repack finds packed objects through indexes it reads once

- `repack -a` reads every object it keeps twice: once to walk what is
  reachable, and again for the pack encoder. Each read listed
  `objects/pack` and loaded pack indexes until it found the object, so on a
  repository of many packs most of the time went to opening files. repack
  now loads the pack indexes once, after recovering any interrupted
  retirement and verifying the existing packs, and reads through them.
- The new pack's read back and prune-packed still read the files afresh:
  the indexes loaded before the new pack was written do not list it.
- Nothing repack writes changes.

### Packing many small objects builds its compression tables once

- The pack encoder used by `repack` and `pack-objects` deflates each object,
  and each of up to ten candidate deltas, through one set of zlib match
  tables kept for the whole pack. Before, every deflate built and dropped
  two tables of 32,768 entries, which was most of the time spent compressing
  a repository of many small objects.
- The packs it writes are the same files as before, byte for byte.

### repack retires old packs after one read back

- `repack -a -d` read the whole new pack back again before removing each old
  pack, so the silent time after its last progress record grew with the
  number of packs times the size of the pack. It now reads the new pack back
  once. Before each removal it checks only that the new pack and index are
  still the files it read back (type, size, mode, owner, inode and times).
- If either file was removed, replaced or written since, retirement stops
  with "repack retirement replacement changed". The retirement record and
  every remaining old pack stay, as with any other interruption.
- The check reads no bytes. A write that keeps the size and inode within one
  tick of the file system's ctime clock after the pack was installed, or
  decay of the stored bytes during retirement, is no longer caught before
  the next removal. The same repack still names it when its prune-packed
  step reads every remaining pack back whole, and ordinary reads and `fsck`
  check every object they read.

### repack shows its progress

- `repack -a -n`, `repack -a -d -n` and `repack -a -d -k -n` without `-q`
  now repack and exit 0. Before, each refused with exit 2 ("repack progress
  and empty-output policy (use -q)") and changed nothing. Their output in a
  pipe is Git's: nothing, or `Nothing new to pack.` on stdout when no new pack
  is written.
- On a terminal, or with `--progress`, repack shows the shared progress
  indicator through its phases. `-q` still silences it.
- Every other repack refusal is unchanged: incremental selection, server-info
  publication, `-k` without `-d` and `-A`. `gc` remains unsupported.

## 0.1.0 — 2026-12-10

- First 0.1.0 preview of Git-compatible objects, local history, worktree operations and experimental transports. This is not a complete replacement for Git.
- Align the package and CLI release version. Release builds record the compiler observed at build time; local source builds report unrecorded provenance.
- Require every gate leaf at the exact tag before staging macOS arm64 and Linux x86-64 archives with SHA-256 sidecars. Releases remain drafts until explicitly published.
- Pull, merge, diff and commit handle files up to 1,000,000,000 bytes where they stopped at 16 MiB; a fast-forward pull of one commit takes about 2 to 3 times Git's CPU, and the diff and pull speed rows carry ceilings checked on every gate take.
- Reading the index of a large tree takes near-linear time, adding thousands of files is held to Git's index and a memory bound, and change summaries count lines with no bound on differing lines.
- Follow symbolic links in pulls, read clones Git made, pull a week's work, and end a fetch from a remote that stops sending with a named line (30 seconds without pack data, 120 before the first byte).
- Read local time zones and identities as Git does, name directories the walk cannot open, and handle submodules and the everyday wire gaps over smart HTTP.
- `fsck` names a damaged, malformed or wrong-type object in Git's words, and exits as Git's does.
- Abbreviated object names start at Git's length (`core.abbrev` unset or `auto`) and grow until they are unique.
- A merge, checkout, switch, cherry-pick or `reset --hard` runs every check before its first write: it refuses as Git refuses, or completes, and never leaves the work tree half moved.
- Built with wolf 0.2.44 and lupin 0.1.63, pinned by digest in `wolf-toolchain.toml`.
- The entries below give the detail of each part of this release.

### probe builds outside the per-command bounds

- The ancestry-reads and transition-rerun rows built their probes under the
  bound each of their fixture commands gets, 300 and 120 seconds. A release
  build on a slower host can take longer than that, and the leaf failed before
  any row ran. check-merge and check-worktree now build both probes, as they
  build the other probes, and pass them with `--probe`; a probe that is not
  there is refused by name. No row, expected result or bound on a fixture
  command changes.

### a portable native child for measurement floors

- Resolve `true` through `PATH` for the add, pull, diff, transport-helper and speed
  measurement floors and the process-measurement regression. macOS supplies
  `/usr/bin/true`, not `/bin/true`; the regression failed with child exit 127
  before its memory assertion. A missing executable now refuses by name, and
  a relative `PATH` yields a stable absolute command before the child changes
  directory. No native-parent behavior, oracle identity or measurement bound
  changes. The diff unit gate includes the resolver's path and refusal rows.

### the release gate completes after a planned skip; the field leg is information

- The release workflows call the shared release infrastructure at
  `3b8c9e75`, and the release gate is regenerated from `ci.yml` by its
  adapter. Its `complete` job now runs when `verify` and `tier` succeed,
  whatever an earlier job was planned to do. Before, a job the plan skipped
  by design skipped `complete` too, and a tag would have made no draft.
  `ci/local-gate-test.py` checks this from the gate's own needs.
- The macOS Homebrew git field leg is information, not a verdict. The full
  tier still runs it, but `tier` no longer needs it and `ci/tiers.py`'s
  verdict does not judge it. Its job continues on error, and each step has
  a limit that leaves the job time, so a Homebrew outage or a hang can no
  longer fail or cancel the gate (`ci/tiers-test.py`, T22).
- No test holds den's version line: `tools/oracle.py` and
  `tools/vc03-counts.py` read it from `src/wolf.pkg` (`ci/tiers-test.py`,
  T21).

### wolf 0.2.44 and literal transport helper failures

- Build with wolf 0.2.44 and its bundled standard library, keeping lupin
  0.1.63. Retain the release identities and checked archive hashes; an
  independent identity row refuses an old archive digest under the new version.
- A literal helper path through a regular file now keeps the compiler's
  `io` / ENOTDIR result. Preserve its errno before closing pipes, then report
  the failed local service through the existing shell diagnostic, as Git does.
  Missing helpers and bare-name PATH lookup keep their existing behavior.

### the Linux every-gate job has 240 minutes

- The Linux job that runs every gate leaf had a 180-minute limit, and its
  runs had grown to 170 to 179 minutes. A labelled run was cancelled at the
  limit while still passing rows, with no row failed. The limit is now 240
  minutes in `ci.yml` and in the release gate generated from it. The rows
  that pin it, `T4-linux-budget` in `ci/tiers-test.py` and the job's copy in
  `ci/local-gate-baseline.json`, read 240.

### commit and write-tree held to their ratios against Git

- `ratio-commit` and `ratio-write-tree` are judged like every other ratio
  row. Each is listed at trunk's take before commit and write-tree stopped
  reading every staged object (commit 71.56 times Git's CPU and 25.91 times
  its peak, write-tree 1109.38 and 21.87), with a regression guard from the
  record after that change: commit fails over 19.00 times Git's CPU and
  17.00 times its peak (each times the ratchet), write-tree over 10.00 and
  8.50.
- `tools/ratio-scale-test.py` says which of its repositories hold 44 packs:
  the pull seeds. The status, diff, stash, commit and write-tree checkouts
  are plain clones, one pack each.

### commit, write-tree, stash and merge check that an unchanged object exists, as Git does

- `commit` and `write-tree` read every staged object whole to write past
  it: 12,000 reads at 12,000 files, and a reopening of the repository for
  each tree written. They now check that each exists through one batch
  reader, as Git does, and write trees through that reader. A missing
  object is named in Git's words (`error: invalid object <mode> <id> for
  '<path>'`; commit exits 1, write-tree 128). A damaged, oversize or
  wrong-type object is no longer refused there; its first reader refuses
  it, and `fsck` names it.
- `write_loaded` (stash's and merge's trees and blobs) checks that an
  object of the name exists, where it read the stored copy and compared
  it. Where Git reads such a tree again in the same command, den does too:
  stash reads the index tree it wrote, as Git's stash does, and merge reads
  the result's trees where they differ from HEAD's, as Git's checkout does,
  so a damaged or replaced stored tree is still refused before anything
  moves. A merge whose result blob is stored with other bytes is refused
  when den reads the blob for its checkout, where Git writes those bytes.
- `ratio-commit` and `ratio-write-tree` join the ratio rows, measure-only
  until their bounds are frozen from a record. `tools/write-damage-test.py`
  holds 16 rows beside the pinned Git.

### fsck names a damaged, malformed or wrong-type object

- `den fsck` stopped with exit 2 ("not yet implemented") on a loose object
  whose stream does not inflate, on one whose header does not decode, and
  on an index entry naming a tree or a commit under a blob's mode. It now
  prints what Git's fsck prints and exits as Git's does: the inflate error
  in zlib's words, whether the object stopped in its header's first 32
  bytes or in its contents, `<id>: object corrupt or missing`, and
  `missing blob <id>` (exit 3); a body shorter than its header says, as the
  hash-path mismatch of the object padded with zero bytes to that size; and
  `object <id> is a tree, not a blob` with the exit status left alone.
  Shapes whose text was not measured keep a named refusal, among them a
  distance too far back past the header: Git's zlib, reading the object in
  two calls, was seen to read that distance from its window and stop later
  instead. The inflater records each refusal's reason as a number, written
  only as it refuses (den#222).
  `tools/fsck-damage-test.py`: 15 rows beside the pinned Git.

### stash push's reset reuses the scan's flattened HEAD

- `stash push` flattened HEAD's tree twice: in the scan of the work tree,
  and again for the reset after the stash was written, reading every tree
  of HEAD a second time. The reset now takes the scan's list.
- Every output, exit and object is unchanged. `ratio-stash`'s CPU guard
  falls to 11.00.

### the pinned image installs from a fixed snapshot of the archive

- `ci/oracle.Containerfile` installed its packages from Ubuntu's live
  archive, so a rebuild took whatever the archive held that day. When
  openssl moved from 3.0.13-0ubuntu3.16 to 3.17, the HTTP rows, which pin
  OpenSSL's binary and libraries by sha256, stopped at their digest check.
  The image now installs from snapshot.ubuntu.com at 20261201T000000Z,
  whose openssl is the one the rows pin, and prints the installed versions
  of openssl, libssl3t64 and libssl-dev. The digest checks stay; moving the
  snapshot is a change of its own. The image is amd64 only, as the snapshot
  service serves no ports.

### stash builds its trees in a region; a transition its cache tree

- `stash` built the index tree and the work tree in its own arena and kept
  both assemblies (every tree's bytes, and the build's directories and
  entries) until it exited: at 12,000 files about 74 MB of its 346 MB peak.
  They are now built and written in a region that hands out only the root
  id.
- A switch, merge or hard transition builds the next index's cache tree the
  same way, in a region that hands out only the cache tree's bytes.
- Every output, exit and object is unchanged. `ratio-stash`'s peak guard
  falls to 16.00.

### wolf 0.2.42

- den is built with wolf 0.2.42 (95e4053) and the std it bundles (d58f9e1c);
  lupin stays at 0.1.63 (2becebc4). The newest-release leaf builds with 0.2.42
  too. The release was read twice from the release API, and every pinned archive
  was hashed (`notes/pins-0.2.42/`).

### a hard reset checks that an unchanged path's blob exists, and does not read it

- A hard transition (`reset --hard`, `checkout -f`, the reset inside `stash`,
  `rebase`, `submodule update --force`) read the blob of every path it
  targets before writing anything. That included paths where the index and
  the work tree already hold the target's blob, which nothing writes. For
  `stash` at 12,000 files that was every blob, read whole and inflated,
  more than half of the command's instructions. Such a path is now checked
  to exist (a lookup in the parsed pack indexes, then the loose path), as
  Git checks, when no attribute rule is possible.
- So a damaged blob at a path the transition does not change no longer
  stops it, as it does not stop Git. A missing one still refuses as before
  (`fatal: not_found`), where Git completes under `reset --hard`,
  `checkout -f` and `submodule update`: den is stricter there.
- `tools/hard-damage-test.py` holds both cases for each caller beside the
  pinned Git: parity where the blob is damaged, and den's named refusal,
  with Git's answer beside it, where it is missing. `rebase` over a damaged
  blob still refuses at its commit, which reads every blob in the index.
- `ratio-stash`'s CPU guard falls to 20.00.

### stash writes its trees through one batch reader

- `stash push` wrote each tree of the index commit and the work-tree commit
  with the object store's plain write, which reopens the repository, parses
  its configuration and reloads every pack index before it finds the tree
  already stored: 10,005 writes at 12,000 files, nearly all of trees stored
  already. That was about a quarter of the command's instructions, and
  246 MB of its peak, all of it configuration and repository state kept
  until the command exits. A batch reader per tree assembly now answers
  from pack indexes parsed once, as the merge's tree assembly does; a tree
  not yet stored is written as before.
- `tools/ratio-scale-test.py` lowers `ratio-stash`'s CPU guard to 40.00 and
  adds a peak guard of 22.00. The guards are regression guards, not the
  speed bar.

### stash pairs its paths in one pass

- `stash push` paired the index with the work tree by comparing every index
  entry with every work-tree file, and found which HEAD paths the index
  lacks by comparing every HEAD entry with every index entry: 2n² path
  compares, 288,000,000 at 12,000 paths, about 39% of the command's
  instructions on the native tier. It now builds one map per list, keyed by
  each path's bytes spelled as hex, so pairing still means equal bytes and
  nothing else: case, Unicode normalisation and separators stay as distinct
  as they were. The maps live in a region; only the positions leave it.
- `tools/stash-test.py` holds the pairing among byte-order neighbours of
  `a/b` (`a+b`, `a-b`, `a.b`, `a0`, `ab`) and between two names that differ
  only in case (where the filesystem keeps both), each with a HEAD path
  dropped from the index but kept on disk; and where HEAD's directory `a`
  becomes a file `a`, added or untracked.
- `tools/ratio-scale-test.py` measures `stash` against Git (`ratio-stash`,
  listed at its first record, 59.60 times Git's CPU and 28.82 times its
  peak). A new regression guard, `CEILING`, holds its CPU at 48.00 times
  Git's and fails it over 52.80, the guard times the ratchet: red before this
  change, green after it. The guard is not the speed bar, which stays 2.0
  times Git: writing stash's trees through the batch reader, and reading only
  the blobs its reset needs, are each to lower it again.

### the index kept after a commit is the one its written bytes parse to

- Since den#204, a command that commits the index and then opens another
  transaction keeps the index it committed when the file under index.lock
  holds the bytes that commit wrote (`stash push` does). It kept the value
  as held in memory, which can differ from a parse of those bytes where the
  write derives a field again: the version (anything but 4 is written as 2,
  or 3 when an entry has extended flags) and each entry's name-length and
  extended flag bits (den#205). No output is known to have changed. The
  value is now kept in its written form: the write and the kept value go
  through one function, so what is kept is what a parse of the written
  bytes gives.
- `tools/index-once-test.py` compares the value kept with a fresh read field
  by field in every row, not only by serializing both, which derives each
  entry's name-length and extended flag bits again; and it holds a commit of
  a value held unlike its written form.

### log and show held at both ends of the eight-digit band

- `tools/abbrev-test.py` holds `log` (`--oneline`, `--format=%h %p %t`,
  `-p`) and `show` (`-s --oneline`, and the patch) at 16,384 packed objects
  exactly and at 65,535, the two ends of the band where Git prints eight
  digits (den#110). Each of these rows first requires every short name Git
  prints to have eight digits, so a fixture that left the band would fail
  rather than pass at another length. The patch rows of `log -p` and `show`
  are held below 16,384 and over 65,536 as well.

### the index parsed once per command

- A command that read the index and then opened an index transaction read
  it again under index.lock: a diff whose refresh runs read it twice, and a
  pull, a merge and `stash push` three times, the pull's third read being
  its diffstat reading the index it had just written (den#193). At 12,000
  files each read cost about 65 M instructions and kept about 5.6 MB.
- Such a transaction now takes index.lock exactly as before, reads the file
  under it, and keeps the index the command already parsed when the file's
  bytes are identical to the bytes that index was parsed from; otherwise it
  parses what it has just read. Nothing is trusted but byte equality: the
  same bytes parse to the same index. A transaction after the command's own
  commit compares against the bytes that commit wrote, and keeps the
  committed index in the form those bytes parse to (den#205),
  and a merge's diffstat takes the index the merge committed and reads none.
- `tools/index-once-test.py` holds the held read through
  `probes/index-client`: kept when the file is unchanged (a skipHash index
  included) and after the command's own commit; parsed again when another
  writer changed it, removed it, damaged it, changed only its trailer's last
  byte, or lengthened it behind the same trailer; and a writer holding
  index.lock is refused as before, its index, once installed, the one held.

### the cache-tree extension parsed once per index read, at most about 2 MB of it held

- An index's cache-tree extension was parsed again and again, and every
  parse was kept until the command exited: at 12,000 files about 12.5 M
  instructions and 4.3 MB each, three times on a status, nine on a
  fast-forward pull and fifteen on a merging pull (den#193).
- Reading or writing the index now checks the extension's records and each
  record's entry count in one parse, in a region freed when the check ends.
  The root lookup reads the root record alone; it is only given an index the
  read has accepted. Invalidating a path parses once, and each index edit's
  own check is freed when it ends.
- Measured at 12,000 files, side by side with the previous release build:
  status parses the extension once instead of three times, a diff once per
  index read, a fast-forward pull four times instead of nine and a merging
  pull five instead of fifteen. At each command's heap peak at most about
  2 MB of parse data is still held, against 8.5 to 30 MB before.
- A cache tree damaged after a valid root is still refused at the index
  read, by every command, with the same message as before.
- `tools/index-tree-test.py` counts the parses of a read, an invalidation and
  a write, and the records the root lookup reads, through
  `probes/index-client`. `tools/index-damage-test.py` holds sixteen
  index-reading commands on a damaged cache tree.

### abbreviated names at Git's length, unique, with `core.abbrev=auto`

- Every abbreviated name now starts where Git's does. With `core.abbrev` unset
  or `auto` that is seven digits below 16,384 packed objects, and one more at
  each further factor of four. This covers diff's index lines, log and show,
  `rev-parse --short`, stash, the ambiguity hint, commit's summary line,
  status's detached line, the submodule diff header (by the superproject's
  count), submodule status (by the submodule's) and blame. At 71,991 objects
  these printed seven digits where Git prints nine (den#197).
- A name grows while another object's name begins with it, also when den has
  not stored the object (a changed worktree file, a submodule's commit). Commit's
  summary line, status's detached line and diff's index lines did not grow
  before.
- `core.abbrev=auto` is accepted, and `no`, `off` and `false` give the full
  name. 0 to 3 and words Git cannot read as numbers are refused with Git's
  messages, without the config file and line Git names. blame reads
  `core.abbrev` except for the full name.
- `tools/abbrev-test.py` holds each of these against the pinned Git, below
  16,384 and over 65,536 packed objects, with names whose seven-digit prefix a
  stored object shares. `tools/diff-scale-test.py` drops its `core.abbrev=7`
  pin. The ratio rows' output check loses its den#197 exception, and a row
  whose output differs from Git's now fails.

### an abbreviated name is found by search, not by scanning every packed name

- To find which objects start with a hex prefix, den hex-encoded and tested
  every name in every pack index. Every abbreviated id den prints, and every
  prefix it is given, went through that scan. At 12,000 files (about 72,000
  objects) it was a third of a diff with one changed file and a tenth of a
  fast-forward pull (den#193). The prefix is now found as Git finds it: a
  binary search over its fan-out bucket, then a walk over the few names that
  match.
- A pack index whose names are out of order, or whose fan-out disagrees with
  its names, now answers as Git answers. Git finds a misplaced name neither
  by its full name nor by a prefix. den found it by prefix, and could miss a
  name that was still in place when looked up by its full name. Both
  searches now follow Git's (`bsearch_hash`).
- `tools/pack-prefix-test.py`, in the pack leaf, checks den's answers
  against `git rev-parse --disambiguate` on about 8,000 objects. It checks
  the names examined against a bound read from the fixture's own indexes, and
  checks two damaged indexes against Git.

### the ratio rows' peaks ratchet at 5%; NEAR_GIT is settled

- `NEAR_GIT` is 2.0 for CPU and peak, no longer provisional.
- A listed peak may now grow 5% past its first-record ratio, not 10%. CPU
  keeps 10%. Each metric's band and delist line follow its own tolerance: for
  peaks the band reaches 2.1 and the delist line is 1.90; for CPU they stay at
  2.2 and 1.82. den's peaks moved under 1% across four takes, and the highest
  read 0.5% over its listed figure, so a peak regression of about 5% now
  fails.

### den against Git as a ratio at 12,000 files

- den's near-Git result holds at a few hundred files. At 12,000 files the
  release build is 1.8 to 10 times Git's CPU and 6 to 13 times its peak
  memory: status 1.8x and 1.9x CPU, 6.5x and 5.9x peak; a warm diff 2.8x and
  8.5x; a diff with one file changed 5.6x and 12.6x; a fast-forward pull 7.0x
  and 8.9x; a merging pull 10.0x and 10.6x (den#193).
- `tools/ratio-scale-test.py` holds those as eight rows in the performance
  leaf. A metric passes at or under `NEAR_GIT` times Git's, 2.0 for now, or
  inside a band 10% above it; a metric over the band is a named known excess
  at its first ratio, and fails if it grows more than 10%, or reads 10% under
  the target while still listed. Status and diff take the least of nine runs,
  the pulls of three, in rounds across the rows, and every run is printed.
- Each ratio is den's figure over Git's figure for the row in the first
  record, Git's CPU scaled by a host factor from its three longest commands in
  the take, because Git's short commands move 5 to 10% from take to take. Git's
  own readings are range-checked against that record, and the same-take ratio
  is printed beside it.
- Status and diff are read in place on a cold, a warm and a changed checkout,
  never on copies, each state witnessed first; the pulls run on refreshed
  copies.

### peaks are read with the measured binary evicted from the page cache

- A peak read through `tools/minimal-parent.c` counts the file pages the
  kernel maps in for the measured program, and the kernel maps more of a file
  the page cache already holds. On Linux the same den binary read up to
  1.2 MiB higher when wholly cached than when evicted before each run, and
  two wholly cached copies of it read 600 to 700 KiB apart, so a memory band
  set from one record could trip or pass on how long ago the binary was
  written (den#192).
- The parent's new `--evict` evicts the measured program's own file before it
  starts and writes `REPORT.state` (the file's pages still resident). Every
  measured run of den and of Git in the twelve tools that read peaks through
  the parent now passes it, so both are read in the same state. Reading the
  binary back adds up to about a millisecond of CPU to a small run; no CPU
  bound in those tools is that close.
- `tools/measure-prepared-test.py`, in the porcelain leaf, fails when a call
  that starts the parent omits `--evict` (by the tool's name), or when the
  parent leaves the measured file cached. macOS has no `posix_fadvise`: there
  the parent says so and runs the command, and the residency rows skip.

### a transport helper that cannot start answers as Git does

- A clone, fetch, pull, push or ls-remote whose local helper (`git-upload-pack`
  or `git-receive-pack`, found on PATH or named by `--upload-pack=`,
  `--receive-pack=` or `remote.<name>.uploadpack` / `receivepack`) could not
  start answered exit 2 and `den: wire: io` (den#190). It now answers as Git
  does: the host's `/bin/sh` reports the missing program in its own words,
  then `fatal: Could not read from remote repository.` and Git's two lines of
  advice, exit 128 (1 for pull). The shell runs only for that report, with the
  program and path quoted, and never after a helper has started.
- With no `ssh` to run, the same commands over `ssh://` or `host:path` answer
  `error: cannot run ssh: No such file or directory` and
  `fatal: unable to fork`, exit 128 (1 for pull), as Git does.
- Nothing more is written than before: no clone destination is left, and
  fetch and pull leave FETCH_HEAD empty, as Git does.
- A helper's program word stays one literal word. Git runs it as shell text,
  so `$(…)`, a backquote or `;` in `--upload-pack=` runs a command under Git
  and not under den; there den reports that literal word as missing.
- The wire leaf's `helper-failure` rows hold each case to the pinned Git on
  both tiers, with shell syntax in the repository path and in the program
  word, a helper that starts and exits run once, and the helpers present.

### a transition refuses or completes as Git does, never half-applied

- A merge, checkout, switch, cherry-pick or `reset --hard` whose target adds a
  path found its checks blind to what stood where that path needs a directory.
  An untracked file `zz` where the target adds `zz/new.txt` passed the checks,
  and the transition wrote other files before the write of `zz/new.txt` failed
  with `fatal: not_found`: HEAD and the index unchanged, the work tree half
  moved (den#185). Git refuses before writing anything.
- Every check now runs before any write. A file, symlink or staged file in a
  new directory's place is found by name. An untracked one refuses with Git's
  "untracked working tree files would be overwritten" and its path. An
  untracked directory where the target puts a file refuses with Git's
  "Updating the following directories would lose untracked files in them".
  `reset --hard` removes what is in the way and completes, as Git's does.
- The same holds for a tracked path the target changes. Its directory may
  have become an untracked file, a symlink or an ignored file, or the path
  itself a directory holding an untracked file: Git lists the path among
  its local changes and refuses, and so does den now, before writing. A
  tracked path the target removes that has become such a directory refuses
  with Git's "would lose untracked files"; under `reset --hard` it is kept,
  with Git's "unable to unlink" warning, and the reset completes.
- **Two of these remove what you had, as Git does.** An ignored file, or a
  directory holding only ignored files, standing where the target adds a path
  is deleted, and the merge, checkout, switch, cherry-pick or reset
  completes. A file you staged with `add` but never committed, unchanged
  since, standing where the target adds a directory, is dropped from the
  index and deleted from the work tree, and a fast-forward, checkout or
  switch completes; its content stays in the object store only. That
  happens only where `core.ignorecase` is set, as Git sets it in a
  repository on a case-insensitive file system such as macOS's default;
  where it is not set, as on Linux, the file refuses like an untracked one.
  If you changed that file after staging it, the transition refuses
  instead (and a true merge or cherry-pick refuses either way). A staged
  file you deleted from the work tree, where the target adds a directory,
  is dropped from the index the same way.
- The worktree leaf's `transition-obstruction` rows hold each case to the
  pinned Git: output, exit, HEAD, refs, index and work tree, and nothing
  changed where Git refuses. The cases come from a sweep of every kind of
  thing that can stand in a written path's way, against Git. The
  `transition-rerun` rows' failure after writes began now comes from a
  file-size limit on the probe's own process, a write no check before the
  writes can foresee, since an untracked file in the way no longer gets
  that far.
- A name longer than the file system holds still refuses before writing,
  with den's `not yet implemented: merge safety: io` where Git says
  `cannot stat '…': File name too long`.

### a transition's scratch freed before its cache tree

- A pull's merge or fast-forward moves the work tree in a transition. At
  its end the transition builds the next index's cache tree, and the
  command's peak is that build's end: everything the transition allocated
  before it was still held there. On the pull rows' repository (den#138) a
  merge's transition held 126.2 MB at the merge's peak of 202.4 MB, and the
  build itself 39.9 MB of that.
- The transition now runs up to the build in one region: the work tree's
  scan (itself in a region of its own unless the fast-forward's safety check
  made it already), the checks, the writes and the next index's entries.
  The kept staged paths whose trees the build leaves invalid are found
  there, before the build. Only the next index and that list are copied
  out, so the rest is freed before the build begins.
- A scan that fails in its region is run again outside it, where its
  error's message can leave. A failure after the scan is never run again,
  since the writes have begun: its message is copied out and raised once
  the region is freed. The worktree leaf's `transition-rerun` rows force a
  failure in the scan, in the checks, in a write after earlier writes, and
  in the cache tree, and hold trunk's refusal for each: its text, its exit,
  and the work tree and index after it.
- No row bounds the merge's or the fast-forward's peak yet. One bounds-only
  change, from this change's readings and the merge-base walk's, follows.

### a pull's ancestry walks stop at the merge base

- A pull asks two questions before it merges: is HEAD an ancestor of
  upstream (a fast-forward), and is upstream an ancestor of HEAD (already up
  to date). Each had its own walk, and a walk whose answer is no read every
  commit. On the pull rows' history of 5,000 commits (den#138), a merge pull
  read them all twice and a fast-forward once. The merge command then read
  every commit reachable from either tip again to find the merge base. The
  pull moves 20 commits.
- One walk now finds the merge base (`walk.common`, through
  `mergetree.bases`). It takes commits newest first and marks which tips
  reach each one. It stops when every queued commit is below a commit both
  tips reach. It reads the commits down to the base and the base's parents,
  and nothing under them. Dates only order the walk: a commit whose marks
  grow is walked again, so the bases do not depend on them. A candidate that
  another candidate reaches is dropped. The pull takes both answers from
  that base (`wiregit.pull_ancestry`): HEAD alone is a fast-forward, and
  upstream alone is up to date. Fetch and push keep their own ancestry check.
- Two refusals no longer happen, where Git has neither:
  - a history past 100,000 commits whose bases lie nearer no longer stops at
    `limit: more than 100000 commits in the ancestry walk`;
  - a commit absent deeper than the base's parents, as in a shallow clone
    deep enough, is no longer read. The merge proceeds, with Git's result.

  A commit absent on the walked path refuses as before. That includes a
  shallow boundary at the base itself, since den does not read
  `.git/shallow` here.
- The merge leaf's `ancestry` rows hold the commits a walk reads and its
  answers where history is incomplete or shallow. The merge-base rows add
  skewed, wide, deep and unrelated graphs, each printed with its seed.

### a merge pull row dated as a clock gives it

- The pull rows run every Git command under `tools/env`, whose clock is
  pinned at 1700000000, while the generated history is dated by fast-import
  from 1700000000 on. So the merge row's local commit is dated before its own
  parent, which a commit made after its parent never is. A walk that takes the
  newest commit first meets the whole upstream history before that commit.
- `pull-scale-merge-dated` is the same pull with the local commit dated one
  second after the remote's tip, as a commit made now is. The merge row is
  unchanged beside it.

### an index validated once per value

- A scan of the work tree checks the index it is given, as `index.serialize`
  does: the version, every entry, the extensions and the cache tree's spans.
  It made that check twice, once itself and once more in its rows. A merge pull
  scans five times, so on the pull rows' repository (den#138) it checked its
  index 10 times and serialized it whole each time. Yet one of the two values
  it scans is what `index.parse` just returned, which makes the same checks,
  and the other is checked by its first scan.
- A scan now checks at most once (`worktree.scan_index_held`). A caller that
  holds a value as `index.parse` returned it, or as a scan checked it,
  unchanged since, says so, and the scan makes no check. The merge command does
  this for its dirt and staging checks, both transitions and a fast-forward's
  safety scan, so a merge pull checks its index once, plus the write, and a
  fast-forward only at the write. Every other caller is still checked, in one
  pass where it was two, and a malformed index read from disk is still refused
  by `index.parse`.
- A scan counts its checks (`Snapshot.validations`), and the worktree leaf's
  `scan-validations` rows hold them: none for a held value, one for any other,
  and a value whose cache tree its entries disagree with still refused.

### a merge's transitions release what they read

- A pull or merge moves the work tree and the index in a transition. A
  transition scans the work tree, reads the target's trees and builds the
  next index's trees. All of that stayed in the command's memory until the
  command ended, so a merge's second transition stacked on its first. On the
  pull rows' repository (den#138) each transition kept 142.8 MB, and the
  merge's peak was 390,604 KiB, 23.8 times Git's.
- Each transition now runs in a region of its own, and only the index it
  made is copied out. A diagnostic raised inside is copied out too and raised
  once the region is freed. A transition is never run again to raise its
  error, since it writes files.
- No row bounds the merge's peak yet. The pull rows print it beside Git's,
  and a bound follows from held readings.

### wolf 0.2.41

- den is built with wolf 0.2.41 (0261597), the std it bundles (32a1cd06) and
  lupin 0.1.63 (2becebc4); the newest-release leaf builds with 0.2.41 too. Every
  pinned archive was read twice from the release API and hashed
  (`notes/pins-0.2.41/`). wolf's `Map` now finds keys through a hashed index,
  where the 0.2.36 `Map` compared a key with every entry: the record states what
  that does to the pulls' time.
- `probes/pack-client` built an error inside a region and returned it with `?`
  at two sites, which 0.2.41 refuses (E1010). Each name is now parsed before its
  region opens, and a read that fails inside runs again outside, where its error
  can leave.
- The checked machine's one recorded exception (a pack-payload row it rendered as
  `<value>`) held only for 0.2.36. 0.2.41's checked machine prints the tag, so the
  table is empty.
- The next-wolf candidate leaf and `candidate-wolf.toml` are retired: the build
  they checked (1add9bb) is in 0.2.41. The newest-wolf leaf now reads the pins
  against each other first (`tools/toolchain-pins-test.py`): the newest release is
  never older than the pin, and a candidate must stay ahead of it.
- The newest-wolf leaf now builds what the candidate leaf built: den and the
  five index-check programs on both tiers, and every test program under `src/`
  (nested ones too) on native, with their E1010 counts held equal across tiers.
  `src/mergefile/markers_test.lu` is built by no other leaf. The newest release
  can be downloaded by a workflow's own token, so hosted CI builds them too, which
  it could not do for the candidate.

### a pull's trees and merge plan without scans

- A pull that moves the work tree builds the index's trees, and a merge pull
  plans each path against three sides. Both scanned. Building the trees
  compared each entry's directories with every directory made so far, and the
  merge planner scanned a side for each path it looked up. On the pull rows'
  repository (10,500 files in 5,000 directories, 5,000 commits in 44 packs;
  den#138) that was 51 million comparisons for the trees and 276 million for
  the merge's lookups.
- Building the trees keeps open the directories of the entry before it.
  Entries come in path order, so every entry under one directory is
  contiguous, and an entry finds each of its directories by one comparison at
  its level: 19,999 comparisons for those 10,500 files.
- The merge planner finds a path by binary search where a side is in path
  order, as a side read from a tree or an index is: 758,158 comparisons for
  that merge. A side that is not in order is still scanned.
- On those pulls, instructions fall from 35.9 G to 29.8 G for the
  fast-forward and from 99.8 G to 50.3 G for the merge; the heap peaks fall
  slightly (191.5 MB to 189.4 MB, 404.8 MB to 402.8 MB). CPU falls by less,
  measured beside the previous build on one performance core: from 2.34 s to
  1.98 s for the fast-forward (15%; 25.4 to 21.5 times Git's) and from 5.72 s
  to 3.57 s for the merge (38%; 41.3 to 25.8 times Git's). The removed loops
  were the cheapest instructions, and the merge's system time, about half a
  second, is untouched.
- `index-trees-compares` and `mergetree-at-compares` bound those comparisons,
  and `index-trees-root` and `mergetree-at-plan` check that the trees and the
  plan are the same. The pull rows print den's and Git's user and system CPU
  and their ratio as a reading; they gate no ratio.

### an index read as Git reads it

- den refused an index whose trailing checksum was not the SHA-1 of its
  content. Git reads an index without checking that checksum, and where
  `index.skipHash` is set (`feature.manyFiles` sets it) Git writes twenty zero
  bytes in its place. So den refused every index Git wrote with that setting,
  with `fatal: checksum`. Every read also paid a SHA-1 of the whole index:
  1.6 M of the 11.0 M instructions of a warm `diff --quiet` on the status-speed
  leaf's fixture.
- A read now checks the index's structure as before, but not its trailing
  checksum. `fsck` checks the checksum as Git's does. It accepts the zeros and
  the content's SHA-1. It refuses anything else with Git's two lines,
  `error: bad index file sha1 signature` and `fatal: index file corrupt`, and
  Git's exit, 128, where it exited 2 before.
- What a read no longer catches: a damaged index whose structure still
  parses. A flipped bit in an entry's stat words or object name is now read as
  Git reads it, where den refused it as `checksum`. `fsck` still refuses it.
- den's writes still compute the checksum where `index.skipHash` is set; Git
  writes zeros there. Git reads either.
- `ls-files` on an index den refuses names the cause, as `status` does
  (`fatal: invalid_index`, and so on), not `fatal: den: invalid`. Its exit
  stays 128, as Git's.
- The stat pass of `diff` checked each index path's components again after
  the index read had checked them. It now checks none again. It looks only at
  the components past the directory it last verified, and copies a path only
  when the result keeps it.
- `diff` copied paths and file bodies a byte at a time; an owned path or body
  is now copied in one copy. A string's bytes still go through the byte copy,
  which wolf-lang#927 requires.

### an entry's end from its own stream

- A read found an entry's end from the next entry's offset, so the first read
  from a pack ordered every entry by offset (a radix sort over the whole index)
  and resolved every offset, even for a command that reads one object. It now
  finds the end from the entry's own zlib stream, as Git does, and checks the
  entry's CRC32 after the inflate, over the bytes the stream used; the
  reconstructed identity is checked as before. Opening an index resolves and
  orders nothing. An offset delta's base is read at its offset, and its slot,
  for its CRC, is the one its rebuilt identity names at that offset. An index
  is ordered only by a check of every entry (verify-pack, fsck, installation)
  or by a batch read that keeps its delta bases unhashed.
- A read reads an entry's header in one read of at most 4 KiB, then its
  stream in windows of at most a MiB, each read with one positional read and
  inflated in its own region into one output list. The inflater can now stop
  where its input ends and go on from the stream's last whole block when given
  more (`zlib.inflate_resume`), so each window starts at that block: a window
  reads again at most the block it stopped in, and a read holds one window of
  the pack at a time. The stream may run no further than the least of the bytes
  left before the trailer and the size hint (the declared size, a sixteenth
  more and 64 bytes). The CRC is taken window by window, and compared, as
  before, only once the stream has ended and its size holds, so a corrupt entry
  is refused as it was: by the inflater's name, then by its size, then by its
  CRC.
- A declared size is the entry's own claim, read before any of its bytes are
  checked. The output is reserved to the least of the size, a MiB and what the
  input can make (1,032 bytes a byte), and grows as it is made: doubling to an
  eighth of the size, then the size. A false claim of 400 MiB now reserves a
  MiB; it reserved all of it when the stream behind it was over 400 KiB. A
  sound 16 MiB entry reserves 19 MiB in all, once (1.19 times its size),
  against 16 MiB before.
- What a read of a 16 MiB entry charges, its bytes read and its reservations
  together, counted by the session, against den before this change and Git,
  which maps the entry and holds the output:
  - incompressible (a stream of 16.0 MiB, read in 16 windows): 2.20 times its
    size, against 2.0;
  - compressible (a stream of 0.66 MiB, one window): 1.25 times, against 1.04;
  - four symbols (a stream of 4.7 MiB, five windows): 1.50 times, against 1.29.
  The read reads at most its entry's bytes, a window past them and what each
  window reads again (1.5% more for the incompressible form), and holds a MiB
  of the pack at a time, where it held the whole stream.
- What changes against Git, and against den before:
  - bytes between entries no longer stop a read; Git reads past them too.
    verify-pack and fsck still refuse a stream that does not end where the next
    entry starts, as Git's do;
  - a bit a stream never reads, flipped, is refused by the entry's CRC; Git's
    read does not check the CRC;
  - a damaged stream is now refused by the inflater's name (`pack zlib …`)
    where it was refused as `pack entry CRC`, since the inflate comes first;
  - a false declared size over a stream that truly consumes more than a MiB of
    input is read through its stream and one window past it: 2.1 MB for a
    crafted 1.1 MB stream with 9.5 MB of pack after it, where Git inflates
    through the 1.1 MB. Both refuse it; its reservation stays at a MiB.
- New rows:
  - the inflater's robustness, before any of this: every zlib vector through
    `inflate_sized` (the pack reader's entry point), the codec fuzz through it
    with every prefix of three streams, an in-program fuzz on every tier and on
    the checked machine, and `tools/pack-entry-test.py`: eight corrupt entries
    read beside Git, each refused by name, and a bit-flip sweep of four
    entries' streams;
  - resumption: `tools/codec-resume-test.py` resumes four streams made by
    Python's zlib at every split point, and names the splits inside a stored
    block's length, a dynamic header and a code, between blocks, in the final
    block and in each Adler-32 byte; `src/zlib_resume_test.lu` resumes den's
    own streams and their mutants at seeded splits on every tier and on the
    checked machine; each must answer as whole-buffer inflation does;
  - what a read costs, from the session's counters
    (`probes/pack-client --read-counts`): no order and no offset resolved for
    a read with or without a delta; a false claim's read and reservation; the
    crafted stream's; three 16 MiB entries' reads, reservations and largest
    window, beside what Git's read holds; the incompressible entry's idx CRC
    flipped, refused as `pack entry CRC` across its sixteen windows;
  - `tools/read-scale-test.py`: a 16 MiB blob, incompressible and
    compressible, read beside Git, its CPU and peak bounded against Git's.

### status beside a large pack

- Opening a pack index read the file 64 KiB at a time and copied every byte
  into one list. It parsed each entry into a list of its own, copied the
  20-byte name table again, and ordered the entries by offset with a merge
  sort through that list, about 19 passes for 390,000 objects. It checked
  every entry: the fan-out against the names, the names' order, every offset,
  the large-offset table and duplicate offsets. A pack session then copied the
  parsed index once more to keep it. Beside a pack of 390,000 objects,
  `status` spent 98% of its instructions there: 1,163 M in all, against Git's
  1.26 M.
- The index is now kept as it was read, a MiB at a time, because the
  runtime's positional read returns at most a MiB. Each entry's offset is
  resolved once. The offsets are ordered by a radix sort whose keys carry
  their slot, on 8-bit digits under 65,536 entries and 16-bit digits from
  there. A small index pays 257 counters a pass, so a pull, which opens about
  a thousand small indexes, does not pay a large index's table on each. The
  session moves the index in instead of copying it.
- Opening an index now checks only what any use of it needs, as Git's open
  does: its header and version, a fan-out that never decreases and stays
  within the object count, and its length. A lookup searches the name's own
  fan-out bucket, as Git's does. A read checks the entry it uses: its offset,
  its large-offset reference and its CRC. `verify-pack`, `fsck` and
  installation check every entry. So a read no longer refuses a whole pack
  because some other entry is malformed, and reads of the objects a malformed
  entry does not touch answer as Git's do.
- `fsck` refuses every malformed index Git's `fsck` refuses, and two more by
  name: a name outside its fan-out bucket, and an unused large-offset entry,
  which Git's `fsck` passes. Two reads still differ from Git's, and den is the
  stricter in both. An offset-delta base at a pack offset no index entry names
  is refused, because a read checks each entry's CRC by its slot, while Git
  reads the base there. Where two slots hold one name, the object the lookup
  lands on is refused by its identity, while Git returns it.
- On Linux, in one take beside trunk's code (instructions counted by
  callgrind; resident peaks from the status-scale row):
  - `status` beside the 390,000-object pack: 189.3 M instructions, from
    1,163.0 M (Git: 1.26 M). Its resident peak fell from 67.6 MiB to
    45.2 MiB (Git: 4.8 MiB);
  - the three pull rows: up to date 358.6 M, from 763.9 M; fast-forward
    36.90 G, from 39.74 G; merge 101.05 G, from 104.54 G.
- New rows:
  - `tools/pack-test.py`'s open-counts rows hold an open to one read for each
    MiB of the index, no byte copied one at a time, and ordering work bounded
    by the index's entries. They read counters the session keeps, which
    `probes/pack-client --open-counts` prints. A 20-pack repository holds the
    cost of each open.
  - `tools/pack-idx-entries-test.py` holds six malformed indexes' reads,
    `fsck` and `verify-pack` to the pinned Git's.
  - `tools/status-scale-test.py`'s objects bounds are now 10 times Git's CPU
    plus 0.06 s, and 3 times Git's peak plus 40 MiB.

### the next wolf builds den's test programs too

- `tools/check-candidate-wolf` built only what den ships (den and the five
  index-check programs), not what den tests, so an E1010 in a test program, or
  in a module only a test imports, passed the leaf and the record. It now also
  builds every test program under `src/` (each `*_test.lu`, nested ones too,
  45 today), found when it runs, on native. A test program added later is
  built without an edit to the leaf. One of them,
  `src/mergefile/markers_test.lu`, was built by no gate leaf at all.
- The tests build on native alone because the checker's diagnostics do not
  depend on the tier. The leaf holds that on the programs it builds on both:
  their E1010 counts must agree (`candidate-wolf-tier-independent`).

### den builds with the next wolf

- The next wolf refuses a `?` that hands its caller an error whose payload
  was built inside a `region` block (E1010): the block's memory is freed
  before the caller reads the message, and native and release read freed
  bytes. Built with every diagnostic shown, den had 55 such sites (the first
  25 were listed when the compiler's default limit cut the list), and
  repairing the pack readers revealed 14 more in their callers: once a reader
  raises in its caller's region, a caller that calls it inside a region of its
  own is a site too. Each site now handles its error inside the region, copies
  the message into a binding declared before the region, and raises the same
  tag with it once the region is freed, leaving the region as the `?` did;
  payload-free tags still return from inside. No region is widened and nothing
  more is copied on a success path.
- In the replay loops of cherry-pick and rebase, whose step regions held 5 and
  15 such calls, each step's body moves unchanged into a function of its own
  that opens no region (`pick_step`, `rebase_step`), so each region holds one
  call to handle.
- `tools/check-candidate-wolf` builds den and the five index-check programs on
  both tiers with the next wolf (`candidate-wolf.toml`: the wolf-lang release
  workflow's build of 1add9bb, archives by digest), every diagnostic shown. It
  runs in the record (`tools/gate-record`) only: hosted CI cannot download
  another repository's workflow artifact with its own token. When wolf
  releases this compiler it becomes the newest release in `wolf-toolchain.toml`
  and the leaf and `candidate-wolf.toml` are retired.
- `tools/pack-payload-test.py` reads two malformed packs through every pack
  reader and holds each diagnostic, read after other regions have reused
  memory, to the one the reader built, on native, release and the checked
  machine. `tools/checked-exceptions.json` names the row whose tag the pinned
  compiler's checked machine renders as `<value>`; that entry fails once the
  pin moves or the machine renders the row correctly.

### status stops copying what it is done with

- A warm `status` on the speed rows' fixture (454 tracked files) made about
  11,500 deep list copies, each list costing 46 bytes before its contents in a
  region that never frees: a plain push copies its operand, and the walk, the
  index parser, HEAD's flattened tree and the status rows pushed values they
  never used again. They now move them (`push(take x)`), the walk keeps each
  directory's lstat scratch in its region, and a visit's path moves into its
  file. Measured against the previous trunk in one hold: minor faults 571 to
  440 (native) and 545 to 414 (release), heap peak 1.86 to 1.30 MB, CPU 0.18 ms
  less. Git's status reads about 162 faults; most of the rest is the runtime's
  cost per list (wolf-lang#1177).
- `tools/status-faults-test.py` gates it on both tiers (Linux): the least of
  nine runs, den from an in-memory copy of its binary, at most 448 and 422
  faults.
- `tools/http-live-stall-test.py` also checks that the live rows' pause is
  60 s when `DEN_LIVE_UNREACHABLE_PAUSE` is not set.

### a live row runs once more when the host is out of reach

- The live clone rows (the HTTP leaf's read, identity and self rows, and the
  submodule leaf's clone rows) failed at once when the pinned Git could not
  reach github.com for one of its reads: a record lost its HTTP leaf to a
  35-second outage that the native tier, minutes earlier, did not meet. When
  a read of the pinned Git fails with a failed name lookup or connect, the
  row now prints `RETRY <row> unreachable=<reads>`, waits 60 s
  (`DEN_LIVE_UNREACHABLE_PAUSE`) and runs once more; a second such failure
  fails the row, naming the reads, with no third attempt. Only Git's reads
  decide: a den clone that fails while Git's succeed is never rerun.
- `tools/http-live-stall-test.py` holds it with three local rows: the server
  stops listening after its first fetch and comes back within the pause
  (one RETRY, then PASS), never comes back (one RETRY, then FAIL), or answers
  Git and closes den's fetch (no RETRY, FAIL on the difference).
  `tools/submodule-live-unreachable-test.py` holds the first two for
  live-wolf-web. The live leaf checks its rule on Git's words from that
  outage each time it starts.

### status refreshes the index as Git's does

- `status` writes the index again when an entry it read was stat-dirty with
  its content and mode unchanged, with the stat words Git's status writes. The
  next command then finds the entry stat-clean instead of reading the file
  again. On a clean tree it takes no lock (Git takes one and drops it). A
  lock another process holds leaves the index as it was, silently.
- `GIT_OPTIONAL_LOCKS` is read as Git reads it, and only by status. false,
  no, off, an empty value, or an integer that is zero turns the refresh off.
  A value that is neither a boolean nor an integer ends status with Git's
  message and exit 128. `--no-optional-locks` before the command sets it to
  0, as git(1) has it. Git's diff refreshes the index whatever the variable
  says, and den's diff still does too.
- `tools/status-refresh-test.py` holds the refresh to Git on a clean tree,
  stat-dirty files, changed ones, both together and files dated ahead of the
  index, with optional locks on, off by the variable or the option, and with
  the lock already held, and holds the variable's values to Git's reading.
- The README states that the timed speed rows run with optional locks off.

### status finds each path among its own directory's entries

- `status` looked each path its walk visited up by a binary search of the
  whole index, and looked each file up again the same way to tell tracked
  from untracked: about ten path compares a lookup, each over the full path,
  a fifth of a warm status's instructions on a 454-entry index. The walk now
  searches only the index entries beneath the directory it is in, comparing
  names past the directory's prefix, and the second lookup starts where the
  last file's landed: 6.8 and 3.0 compares a lookup on the test's 600 paths,
  from 10.2.
- The walk sorted its files into path order by comparing their paths (6.4
  compares a file on the test's paths). It now sorts them by the index
  position each lookup already found, and compares paths only between
  untracked files that would sit at one position: 35 to 41 compares for 600
  files, as the host lists the directories.
- When the index's cache tree names HEAD's tree, HEAD's entries are the
  index's own, and status compared each of them, path and id, with its own
  copy. It now takes them as one, looks for further stages only after a
  conflict entry, and passes a file once it has matched it: 2.0 compares a
  path, from 7.0.
- The status scan counts that work and its compares (`Snapshot.walk_lookups`,
  `row_lookups`, `merge_counts`, `sort_counts`). `probes/status-phases`
  prints them and `tools/status-lookups-test.py` bounds them: 8 and 5 a
  lookup, 3 a merge step, 1 a sorted file. The lookup and merge counts are
  exact on every host and tier; the sort's depends on the order the host
  lists a directory, within its bound.
- The warm `status` ceiling of the native build is 3.5, from 4: the record
  read 2.30 against Git's 0.92 ms (ratio 2.52), from 2.63 ms.
- `tools/status-lookups-test.py` makes its probe's directory itself, so it
  runs in a checkout no build has touched.

### a warm diff --quiet without the duplicate work

- A diff of the worktree against the index no longer runs its autoRefreshIndex
  step when every entry was stat-clean and nothing was hashed: that step took
  the index lock, parsed the index a second time and checked every entry's
  stat a second time, and found nothing to refresh. Git takes neither the
  lock nor a second pass there; den now matches it. A tree whose files are
  stat-dirty with their contents unchanged, or that has a racily clean
  entry, refreshes exactly as before.
- Such a diff opens the packs only when it reads a body from them; on a
  clean tree it reads no object and parses no pack index.
- A whole-file read of 64 KiB or less keeps its one chunk as the answer
  instead of copying it into a buffer a byte at a time (about twenty
  instructions a byte). A larger file is still read in chunks into one buffer
  of its size: read in one chunk it was held twice, and `hash-object` of a
  64 MiB file peaked at 131 MiB instead of 67.
- `tools/diff-racy-test.py` observes what each tool does to `.git` (any file
  created or removed there, and whether the index was written again) and
  holds den's worktree diffs to Git's on a clean tree and on a stat-dirty one.
- The warm `diff --quiet` ceilings are 4.5 (native) and 4 (release), from 7
  and 6.

### den builds with the newest wolf release

- The newest wolf release, 0.2.40, refused to compile den (E1010 at the two
  calls of the fetch closure walk's `follow`, `src/wiregit/objects.lu`), while
  the pinned 0.2.36 accepted it. The refusal is right: typing an object the
  repository held (`object.kind_cached`, through `pack.session_kind`) loaded
  the reader's packs when they were not loaded yet, so a first call inside the
  walk's per-step region would have left the reader holding pack indexes the
  region frees. The walk never took that path (its reader's packs load before
  the walk), but the code allowed it. `pack.session_kind` now reads the session
  and never loads it, answering an unopened session through a whole read as
  `pack.session_cached` does. What a fetch or pull checks, prints and writes is
  unchanged, and so are their timings.
- `tools/check-newest-wolf` builds `src/den.lu` on both tiers with the newest
  wolf release and the std it bundles, warnings denied, as well as with the pin;
  it is a gate leaf, so CI and every record run it. The release is pinned by
  digest beside the toolchain (`[wolf-newest]` in `wolf-toolchain.toml`,
  staged by `tools/fetch-newest-wolf`) and raised by hand when wolf releases.
- `tools/pack-test.py` types a base, an offset delta and a reference delta
  through a reader whose packs are not loaded, one region each, and requires
  each kind and the packs still unloaded after every call.

### the speed rows' sampling and band

- The four speed rows whose Git side takes about a millisecond of CPU or less
  (warm `status`, warm `diff --quiet`, and `diff --cached --quiet` cold and
  warm) sum each sample to 1 s of CPU and take nine samples, where they took
  five of 0.2 s. Across the records taken with the rows on, they moved by up
  to 22% between takes, more than the fifth a ceiling leaves above the
  measured ratio; seven takes of the longer sampling on two core sets moved
  by at most 11% (least over least; 7% as the median of per-sample ratios,
  which every row now prints beside it). The other rows keep five samples
  of 0.2 s.
- The ratchet rule is code (`ceiling_for`), and the short rows have a band of
  their own: the spread between takes of their sampling, rounded up to a
  twentieth and never under a fifth. Measured, it is 1.20, the same as every
  other row's fifth, so no ceiling moves. Each row prints the ceiling its take
  would set. `tools/speed-band-test.py` holds the rule, the sampling and the
  band to recorded takes, on every host.
- The speed leaf counted PASS lines and ignored its scripts' exit statuses,
  so a measuring script that stopped after printing its rows (one did, at a
  head of this change, before writing its report) still read sixteen passes.
  The leaf now counts a row only when its line and its script's report agree,
  removes an earlier take's reports first, and fails a missing report by name
  (`tools/speed-summary.py`, held by `tools/speed-summary-test.py`).
- Den's own speed and memory are unchanged: these are the measuring tools.

### fast-forward pull

- A fast-forward `pull` of one commit over `file://` on the 454-file speed
  fixture takes about 2 to 3 times Git's CPU where it took 5 to 23 times
  (record host, den over Git, cold / warm index): native 12.69 / 23.26 ->
  2.08 / 2.92, release 5.14 / 8.77 -> 1.42 / 1.91; den's CPU 841 / 760 ms
  -> 137 / 93 ms native and 337 / 274 ms -> 94 / 62 ms release, against
  Git's 66 / 32 ms. Peak memory 19.6 -> 18.1 MB native and 16.8 -> 15.4 MB
  release, about twice Git's 8.5 MB.
- A fetch's closure check typed each object the received trees name that
  the repository already held by reading it whole: inflating it, checking
  its pack entry's CRC-32 and hashing it, for every unchanged file of the
  tree (most of a pull's time). It now types such an object from its pack
  entry's header, a delta's from its base's (a loose one is still read), and
  does not read it again: a fetch does not re-verify packed objects the
  repository already held, as Git's does not; `fsck` checks every object.
  What a fetch receives is checked as before, and
  `tools/fetch-damage-test.py` (in `tools/check-wire`) holds a pull to
  refusing a received object damaged in transit, leaving the repository as
  it was.
- A fast-forward merge scanned the work tree twice, once for its checks and
  once for its transition, hashing every stat-dirty tracked file each time,
  and built and stored every tree of its target, which it never used; it
  now scans once and assembles no trees.
- A rename's score below 1 MiB sums its span weights from two sorted lists
  instead of a Map, whose every update and lookup scanned its keys: a
  pull's change summary scores each deleted path against each added one,
  twice. The scores are the same.
- A packed read checks an entry of 2,048 bytes or more against its CRC-32
  through the 256-entry table, a byte a step, where it took eight steps a
  byte; the value is the same.
- A fetch of fewer than 100 objects writes them loose through packs opened
  once, where each write's check for a stored copy parsed every pack index
  again.
- The pull speed rows' ceilings came down in two steps, each by the README's
  rule from the record host's measurement and each committed before the
  changes that earn it: native 18 / 34 -> 5 / 6.5 -> 3 / 4, release 7 / 12
  -> 3.5 / 4 -> 3 / 3 (cold / warm). The second step covers four smaller
  changes together, since none alone moves a ceiling by a half step.
- The warm `diff --quiet` speed row of the native build has a ceiling of 7
  where it had 6.5. Three takes of the row on two core sets read 4.89 and
  5.57 (den at 54dc6c8 and at 4f73a20) and 5.93 (den at d7927e2, which also
  carries den#146's changes to object reads); the last fails 6.5 once the
  1.10 guardband applies. Git's side of the row is about 0.6 ms of CPU, and
  the spread between takes of so short a row is wider than the fifth the
  ceilings leave. No other ceiling rises.

### blobs past 16 MiB

- `pull`, `merge`, `diff` (with `--stat`, `--cached` and between commits), a
  rename's score and `commit`'s summary read and count a file as large as an
  object read allows (1,000,000,000 bytes), as checkout and add already did.
  They stopped at 16 MiB (den#145): a pull of a repository whose 18 MB test
  oracle had grown past it fetched, then failed with `limit: an object larger
  than 16777216 bytes` and left HEAD where it was. Under 16 MiB, a diff, a
  commit or a true merge of a file past 200,000 lines stopped too.
- A commit's summary counts lines as a stat does, in space linear in the two
  bodies, where a table of every line pair stopped past 4,000,000 pairs.
- Memory: each object read keeps only the body it returns, a copy or a file
  read takes one buffer of its size, a commit's scans keep no bodies, a true
  merge builds each file's line tables once, and a commit's checks, a
  summary's pairs and a true merge's files are each reclaimed before the
  next. Over a 16 MB
  blob every row of `tools/large-blob-test.py` peaks within four times Git's
  peak plus 64 MiB, but `pull --rebase`, within six: a rebase scans the work
  tree several times, and each scan keeps the bodies of the files it reads.
- `pull --rebase`, a cherry-pick and each replayed commit read only the bodies
  that differ between the trees they compare, as a merge does, where every
  blob of three trees was read for each commit; `show` of a blob and a root
  commit's patch take one past 16 MiB.
- Rename scores of a body past 1 MiB sum their weights in slots, not a Map:
  one renamed 16 MB file took 100 s of CPU. A true merge finds a repeated
  line by its bytes, where two distinct lines whose hashes collided refused.
- The 2,000-line budget of a patch and of a three-way file merge is named
  when reached (Git has none), as is the 128 MiB of file bodies one diff
  holds. `tools/limit-test.py` holds the budget's two.
- The bounds kept as protections name their files: a commit or merge message
  past 16 MiB (`limit: the message file 'NAME' is larger than 16777216
  bytes`, and MERGE_MSG's path) and a configuration file past 1 MiB (`limit:
  the configuration file PATH is larger than 1048576 bytes`). Git takes both;
  `tools/limit-test.py` holds the two messages.
- A line count's totals are a minimal script's, Git's `--minimal`; where
  Git's default diff departs from minimal (a 486,000-line JSON file rewritten
  by a third), den's stat differs from Git's in that file's counts.
- `tools/module-deps.py`, run first by the format gate, holds every package
  manifest (`src/*/wolf.pkg`, `probes/*/wolf.pkg`) to the den modules its
  files `use`: den's own build resolves a sibling module without the entry,
  so a probe that builds the module as a path dependency was the first to
  find `commit` using `difftext` unlisted.

### speed rows for diff and pull

- `tools/check-status-speed` measures sixteen rows where it measured two:
  `status --porcelain`, `diff --quiet`, `diff --cached --quiet` and a
  fast-forward `pull` over `file://`, each with a cold and a warm index, for
  the native and the release build, on the 454-file fixture. A row holds
  den's CPU time to a multiple of the pinned Git's (the least of five
  interleaved samples, a 1.10 guardband) with exit status, output and end
  state equal to Git's, and states both tools' peak memory. The ceilings are
  one table, `tools/speed-bounds.json`, one per row, index state and build,
  set from the record host's measurements: 3 where den is already within 3
  times Git, up to 6.5 for a warm `diff --quiet` and 34 for a warm native
  `pull`, each to be lowered toward 3 by the change that earns it.
- The rows are timed in records taken on the record host, which holds a block
  of cores alone and declares it with `DEN_PERF_ROWS=1`, and not in hosted CI,
  whose runners are shared: there each row prints `NOT MEASURED` by name.
  `tools/speed-rows-test.py` fails if a workflow or the container wrapper
  sets the switch.

### symbolic links in pulls

- `pull` and `merge` carry symbolic links (mode 120000) as Git does: a link's
  blob is its target, so it is compared, counted in the change summary and
  checked out as a link like any other entry. Before, any tree holding a link,
  changed or not, stopped a pull after it had fetched with `merge nonregular
  tree entry` (den#137). A link changed on one side of a true merge is taken
  from that side; a link changed on both sides, or against a file, stays a
  named refusal (`merge of a symbolic link changed on both sides`).
- `tools/pull-test.py` holds to the pinned Git a fast-forward that leaves a
  link alone, retargets one, adds one and removes one, and a true merge that
  retargets a link on one side.

### change summaries of any size

- A stat, numstat or shortstat, and the change summary a pull or merge prints
  after it moves HEAD, count a file's lines with no bound on differing lines
  (den#105). They stopped past 2,000 with a named bound, after the pull had
  moved HEAD, so a caller saw a failed pull: a week of a public repository
  whose generated parser changed by 15,273 lines did. The counts are a
  minimal script's, found in space linear in the two bodies; that week's
  stat now matches Git's byte for byte in 0.3 s. `tools/summary-scale-test.py`
  holds pulls, merges and diffs past 2,000 differing lines to Git's output,
  and a generated table's to a multiple of Git's peak memory.
- A binary file's `Bin` in a stat stands right-aligned in the count column,
  as Git puts it; with a count of four or more digits beside it, den's row
  differed from Git's.

### pulls of a week's work

- A pull, merge, checkout or reset puts the index entries it writes in path
  order without copying them, and a diff puts its changes in path order the
  same way. Each was ordered by an insertion sort that copied every element
  it shifted, and every copy stayed until the command ended: a fast-forward
  pull of a week of a 10,000-file public repository (889 commits, 440 paths
  added beside 133 changed) peaked at 4.0 GB, 2.6 GB of it entry copies and
  1.2 GB copies of the summary's changes with their bodies, where Git peaks
  at 26 MB (den#138). It now peaks at 450 MB, and takes 7.5 s of CPU where it
  took 9.6 s (release; Git 0.9 s). `tools/pull-memory-test.py` holds such a
  pull, with and without its summary, to a multiple of Git's peak.

### clones Git made

- `pull`, `merge`, `commit`, `branch`, `tag`, `switch`, `checkout`, `reset`,
  `revert`, `cherry-pick` and `rebase` work in a clone Git made with its
  default template. Its `.git/hooks` holds only
  Git's disabled samples (`pre-commit.sample` and the rest), which Git never
  runs: githooks(5) enables one only by removing its `.sample` suffix. den
  counted any entry there as a hook it could not run and refused with
  `nonempty hooks directory`, after a pull had already fetched. Entries named
  `*.sample` no longer count; anything else in the hooks directory is still
  refused by name.
- `tools/pull-test.py` (`pull-ff-sample-hooks`) and `tools/commit-oracle.py`
  (`samples-message`) hold a fast-forward pull and a commit in such a clone to
  the pinned Git, with the pinned Git's own samples.

### status of large trees

- Reading an index checks its cache tree against the entries in near-linear
  time. Each directory's record was tested against every entry, and the
  records against one another, so an index of 100,000 entries in 10,000
  directories took den about a minute to read where Git takes 17 ms, and
  plain `status` of 10,000 files in 1,000 directories spent two fifths of its
  time there. `tools/index-scale-test.py` holds `ls-files` of that index to
  Git's CPU time and peak memory.
- The status walk finds a directory's gitlink entry by binary search. It
  scanned every index entry for each directory it met, so status of 20,000
  files, one in each of 20,000 directories, took 6.7 s where Git takes
  0.15 s. `tools/status-scale-test.py` holds that shape to Git's CPU time and
  peak memory.
- Opening a repository's packs no longer hashes each pack index whole or
  spells every object name in it in hex. An index keeps its name table as
  stored, and a name is spelled only when one is printed. Git's reads skip
  that checksum too; verify-pack and fsck still check it. Status beside
  390,000 packed objects took 0.71 s where Git takes a millisecond, and now
  takes 0.20 s. `tools/status-scale-test.py`'s objects shape holds it to Git's
  CPU time and peak memory.
- `status` keeps about what it needs. Nothing is freed before a region ends,
  so every outgrown list buffer, every lstat record, listing and absolute path
  of its walk, and its copies of the index stayed until it exited. Status of
  10,000 files in 1,000 directories peaked at 68 MB, nearly ten times Git's
  7 MB; it now peaks at 36 MB. Status of 20,000 files, one in each of 20,000
  directories, went from 230 MB to 137 MB. A pack file's byte range is read
  into one buffer of its size, where it grew a byte at a time.
  `tools/status-scale-test.py` holds both shapes to Git's peak memory.
- SHA-1 runs about two and a half times as fast in a native build. Each block
  is unrolled over 32-bit words; the rounds read and wrote a list for each
  schedule word and masked a 64-bit value after each operation. A whole-file
  read makes one buffer of the file's size, where it kept about twice the
  file in outgrown buffers. `hash-object` of a 64 MiB file took 1.14 s and
  134 MB where Git takes 0.24 s and 70 MB; it now takes 0.44 s and 69 MB.
  A status that must hash its files gains the same. `tools/hash-scale-test.py`
  holds `hash-object` to Git's CPU time and peak memory.

### adding thousands of files

- Repositories whose `.gitattributes` say `* text=auto eol=lf`, mark files
  `binary` or `-diff`, or name diff and merge drivers no longer make status,
  add, commit, checkout, restore, reset, pull, diff or log refuse (den#102,
  first step). Attributes resolve per path and per field in Git's order, the
  `binary` macro in place. LF bodies under `text`, `text=auto` and `eol=lf`
  are stored and compared as they are; a CR-LF body that Git would clean
  still refuses by name, since this step does not normalize. Binary
  attributes and a configured `diff.<name>.binary` shape patches, stats and
  commit summaries as in Git. Unconfigured diff, merge and filter drivers
  behave as Git's defaults; merges honor `-merge`, `binary` and
  `conflict-marker-size`. Configured drivers, the built-in `union` merge,
  the built-in diff hunk-header drivers in patches, `eol=crlf`, `ident` and
  working-tree encodings refuse by name.
- Status, diff and diff's index refresh take a tracked file whose stat data
  still matches its index entry as that entry's blob, unread, whatever its
  attributes say, as Git does (den#102, second step). A clean checkout under
  `eol=crlf` or `ident` is clean instead of refused, and `* text=auto eol=lf`
  no longer makes status and `diff --quiet` read every tracked body. A changed
  or racily clean file under those attributes still refuses by name.
- `diff --binary` prints full object ids only for a file it renders as a
  binary patch; text hunks keep abbreviated ids, as Git prints them.
- `add` of several thousand new files no longer runs out of memory (den#91).
  Everything an add allocated was held until it exited: 512 KiB of
  compression tables for each object it wrote, and about five copies of the
  whole index for each path it staged, so 5000 new files needed about 25 GiB
  where Git takes 5 MiB. Each file's object is now written in its own region,
  the walk's scratch dies in a region of its own, and the index is staged
  once, in one pass, with the same bytes as before.
- `add .`, `add -A`, `add -u` and `commit -a` leave alone an entry whose
  file's stat data still matches it and is not racily clean, as Git does: its
  cache-tree records stay valid, so the index `add .` writes over an unchanged
  tree is Git's. A stat-dirty entry is staged again, as before and as in Git,
  and so is one whose mtime falls in the index file's own second or later.
  `add .` over 2000 unchanged files, and `commit -a` of one change among them,
  ran out of memory before.
- `commit` writes the cache tree's subtrees in Git's order, shorter names
  first and names of one length by their bytes (den#123). Past ten sibling
  directories (`d9`, `d10`) den's index differed from Git's.
- Each SHA-1 state reserves its lists, so hashing a file leaves no list growth
  behind; `commit -a` of 2000 files peaks about 19 MiB lower.
- `tools/add-scale-test.py` holds `add .` of 500, 2000 and 5000 new files, and
  `add .` over 2000 tracked ones, to the pinned Git: the same index, cache
  tree included, under a 64 MiB peak measured from `tools/minimal-parent.c`.
  Its `commit -a` rows, over 1000 and 2000 tracked files, must equal Git's
  index and grow linearly; commit's own per-file memory is a later change.

### a remote that stops sending (den#118)

- A fetch from a remote that stops sending now ends with a named line
  instead of waiting until something outside kills it. Every read of an
  HTTP connection, plain or TLS, already waited at most 30 seconds; a remote
  that kept the connection busy with keepalive or progress packets but sent
  no pack data was never bounded, and den waited as Git does.
- A fetch's pack stream now needs pack data: 30 seconds with none once the
  pack has begun, 120 seconds before its first byte. The lines are `fatal:
  the remote sent no pack data for 30 seconds` (or `for 120 seconds`) and,
  for a read that receives nothing at all, `fatal: the remote sent nothing for
  30 seconds` (it was `den: wire: Unsupported(TLS timeout)` or `HTTP read
  timeout`). Clone and fetch exit 128, pull 1; a submodule update reports a
  failed clone. `DEN_STALL_SECONDS` sets the bound.
- `tools/http-stall-test.py` holds clone and submodule update to the bound
  against a local remote, plain and TLS, that stops mid-pack: silent, sending
  keepalives, sending progress, or before any pack data.

### local time zones

- `commit` no longer refuses a `TZ` other than UTC (den#84). A date den is
  not given takes the offset in force at that instant in the local zone, as
  Git does: `TZ`, or `/etc/localtime` when `TZ` is unset, read as Git's C
  library reads it: POSIX rules with daylight saving on both sides of a
  change, fixed offsets, zone names with and without a zone database, `:name`
  and paths.
- `tag -a`, `merge`, `stash`, `revert`, `cherry-pick`, `rebase`, `notes`,
  `branch`, `switch`, `reset` and every reflog line now write the local
  offset; before, they wrote `+0000` whatever `TZ` said.
- A `TZ` value the standard library refuses is read as the C library reads
  it, measured: an unreadable value is UTC, out-of-range offsets are held,
  a rule-less daylight zone takes the US rules, and the C library's
  readings of a missing daylight name, a missing or unreadable rule and
  bytes after a rule are reproduced. The few malformed rules den does not
  reproduce are refused by name, only when a date needs the local zone.
- Dates given without a zone (`--date`, `GIT_AUTHOR_DATE`,
  `GIT_COMMITTER_DATE`, amend's re-read author) are read in the local zone
  as Git reads them, including the skipped and repeated hours of a change;
  `@N` and bare epoch seconds below 100000000 are `invalid date format`, as
  in Git.
- `tools/zone-test.py` holds stamped, dated, wall-clock, amended,
  every-verb, shell-startup and seeded-corpus rows to the pinned Git.

### directories the walk cannot open

- `status`, `add -A`, `add .`, `add -u` and `commit -a` no longer stop with a
  bare `fatal: denied` at a directory they may not open (den#80). As Git
  does, the walk warns `could not open directory 'DIR/': Permission denied`
  when it looks for untracked files and goes on as if the directory were
  empty; tracked paths below it are looked up by name, and status reports
  one it may not look up as `PATH: Permission denied`, unchanged.
- `add` no longer opens an ignored directory (unless `-f`), as Git does not.
- A work-tree `.gitignore` that cannot be read is a warning, as in Git; an
  entry that cannot be looked up is untracked for status and Git's
  `fatal: unable to stat 'PATH': Permission denied` for add.
- A tracked path below such a directory whose lookup is denied stays a named
  refusal for `add` and `commit -a`.
- `tools/denied-test.py` holds 100 unprivileged rows to the pinned Git.

### identities as Git reads them

- Clone, fetch, push, `upload-pack` and `receive-pack` validate no author,
  committer or tagger line, as Git's defaults do: a history holding
  `walker0643 <>` (i3's commit 5f453914) clones, as it does with Git.
  `fetch.fsckObjects`, `receive.fsckObjects` and `transfer.fsckObjects` set
  true are refused by name: den does not run Git's full object checks.
- `fsck` reports identity lines as `git fsck` does: the ten author/committer
  message ids and their text, the first one of each object, in Git's order,
  exit 1.
- `log`, `show`, tags and `blame` read identities from their stored bytes,
  split as Git splits them, with Git's dates for every stored form (zones
  outside the clock, years past 9999, dates it cannot read) and Git's fatal
  lines; a line Git cannot split prints as Git prints it.
- User formats: `--format=`, `format:` and `tformat:` with `%H %h %T %t %P %p
  %s %b %B %n %%` and the author and committer placeholders; any other
  placeholder is refused by name.
- Writing: an explicitly empty email is written as `<>`; an empty name is
  refused with Git's message, after its identity advice when it came from
  configuration; names and emails are cleaned as Git cleans them.
  cherry-pick and rebase keep a picked author's stored bytes; amend re-reads
  the author as Git does.
- `log -n` with no exclusion stops its walk after the count plus the skip:
  `log -1` reads one commit, and a history past the walk's 10,000 commits is
  no longer refused for a count.
- `tools/identity-test.py` holds every identity shape to the pinned Git, and
  `tools/identity-census.py` runs the checker, a clone and the readers over
  real histories; the live row clones i3's public repository.

### submodules

- Every reader knows a gitlink: `ls-tree` and `ls-files -s` (new, bounded),
  diff's `Subproject commit <id>` pseudo-blob with `-dirty`,
  `--submodule=short|log|diff`, `diff.submodule`, `--ignore-submodules` and
  `submodule.<name>.ignore`; status's long, short and porcelain v1 forms with
  Git's `(new commits, modified content, untracked content)` and its hint.
- `clone --recurse-submodules[=<pathspec>]` and `submodule status`, `init`,
  `update`, `sync` and `foreach`, with the layout Git writes:
  `.git/modules/<name>`, the worktree's `.git` file and `core.worktree`.
  Relative URLs resolve as Git resolves them (171 measured resolutions are
  units); a recorded commit no ref reaches is fetched by id.
- `url.<base>.insteadOf` and `pushInsteadOf` on every transport, and
  `protocol.allow`, `protocol.<name>.allow` and `GIT_PROTOCOL_FROM_USER`: a
  `file://` submodule is refused by default exactly as Git refuses it, while
  a `file://` clone the user typed still works.
- `add`, `commit -a`, `reset`, `checkout`, `switch` and `rm` handle gitlinks
  without entering a submodule; `rm` of a submodule removes its worktree and
  its `.gitmodules` section. `checkout` and `switch` print the local changes
  and tracking lines Git prints: a staged change too, by how the worktree
  differs from HEAD, and no list after `switch` or `checkout -b` names no
  start point. A staged change a switch keeps leaves its trees invalid in the
  index, as Git's does.
- `checkout`, `switch` and `reset` work in any clone: they run where
  branches have upstreams, held to Git over every transport by
  `tools/clone-work-test.py`. Making a tracking branch from a remote-tracking
  start point, or by guessing a remote's branch, is refused by name.
  `checkout <tree-ish> -- <paths>` is new. `stash` in a superproject is
  refused by name.
- `fetch` and `pull` fetch submodules on demand, by
  `--recurse-submodules[=yes|on-demand|no]`, `fetch.recurseSubmodules`,
  `submodule.<name>.fetchRecurseSubmodules` and `submodule.recurse`, nested
  submodules included, with Git's error list. `pull` merges a gitlink moved
  on one side through; both sides moved is refused by name.
- `checkout`, `switch`, `reset --hard` and `pull` with `--recurse-submodules`
  or `submodule.recurse` move the active submodules with the superproject,
  refuse first over a submodule's local changes unless forced, and empty a
  submodule the target drops.
- Live rows clone wolf-web with `--recurse-submodules` by both tools and
  compare every repository, and read wolf-interp's, wolf-std's and
  wolf-lsp's release-pinned gitlinks, over https (named SKIPs offline).
- Hostile `.gitmodules` input is refused or warned about as Git does:
  suspicious names, dash URLs and paths, missing URLs or commits, invalid
  values, bad config lines (`bad config line N in file ...`, naming the
  line Git names for a broken section header; a blank between a
  subsection's closing quote and its bracket is refused, as Git refuses it).
- A clone over a URL transport packs its remote-tracking refs, quotes a URL
  in `config` only when needed and leaves no empty `hooks/`, as Git does.
- `submodule add`, `deinit`, `set-url`, `set-branch`, `summary`,
  `absorbgitdirs`, `push --recurse-submodules`, `update --remote`,
  `--merge` and `--rebase`, and clone's `--shallow-submodules` are refusals
  by name.
- `tools/check-submodule` runs the units and every row family natively and
  in release; the gate runs it after the everyday step.

### everyday wire gaps

- Push places a short destination as git-push(1) does (den#71): each source
  resolves first by gitrevisions(7)'s order (`src refspec X does not match
  any`, `matches more than one`), a short destination is the one remote ref it
  names (`dst refspec X matches more than one` for two), else the source's
  `refs/heads/` or `refs/tags/`, else Git's refusal with its type-specific hint.
  A source no longer has to be a branch or tag: object ids, `X~0` and remote
  tracking refs push to a full or remote-matched destination.
- Clone with no directory clones into the URL's humanish name, `NAME.git`
  under `--bare` (den#72); an existing empty directory is filled; an occupied
  destination refuses with Git's diagnostic; an empty repository's clone
  prints Git's warning; operand errors are named refusals. A local clone finds
  `PATH`, `PATH/.git` or `PATH.git`, and honours the source's `lsrefs.unborn`.
- `ls-remote` (den#68) over ls-refs on every transport: `--heads`/`--branches`,
  `--tags`, `--refs`, `--symref`, `--exit-code`, `-q`, `--upload-pack` and
  tail-matched glob patterns, with Git's output and exit codes.
- `rev-parse` (den#69): revisions, `--verify`, `-q`, `--abbrev-ref`,
  `--symbolic-full-name`, `--short`, `--show-toplevel`, `--git-dir`,
  `--absolute-git-dir`, `--is-inside-work-tree`, `--is-inside-git-dir`,
  `--is-bare-repository`, `--show-prefix`, `--show-cdup` and `--`. The revision
  grammar resolves `B@{upstream}` and `@{u}` with Git's refusals. Discovery
  honours `GIT_CEILING_DIRECTORIES`.
- `fetch REMOTE REFSPEC...` for a configured remote (den#70): full and short
  sources, globs, negative refspecs, `tag NAME`, no destination, `+` and `-f`,
  Git's fast-forward and tag-clobber rejections, the opportunistic
  remote-tracking update, followed tags, FETCH_HEAD and Git's report.
- Clone memory (den#63): the issue's quadratic was gone since the streamed
  indexer; what remained was linear but large, from the pack index parsed per
  read outside a reader and kept outside a region, and from the closure walk's
  queue of names. The idx parse keeps one name an object, tree walks reclaim
  their readers, and the closure walk queues ranks.
- Clone CPU (den#63): a checkout, switch, reset, restore or merge abort reads
  its blobs through one reader, so the pack index is parsed once rather than
  twice for every file written; a read through an opened reader re-checks its
  pack's size, header and trailer binding without rescanning every offset. A
  reader whose packs cannot open up front still serves loose objects, and
  fails a packed read with the error a single read gives.
- Checkout syncs (den#63): checked-out files and their directories are no
  longer synced one by one, as the pinned Git syncs none and git-config(1)'s
  core.fsync names no component for them; the received pack, refs, the index
  and the configuration keep their syncs.
- No fixed object count on the wire (den#73): serving a clone or fetch,
  pushing and receiving a push have no 10,000-object bound and no aggregate
  body cap. The closure walk reads through one reader whose cache rebuilds a
  delta chain's bases once, keeps its sets hashed and each object as bytes and
  ints; the served or pushed pack streams to a temporary and goes out in
  windows; a pushed pack goes through the streamed indexer and is kept as a
  pack at 100 objects or more, as Git's receive-pack keeps it. The protocol's
  want, have, ref and command counts are gone; each request stays bounded in
  bytes. Deflate keeps its match tables across a writer's objects and builds
  its codes in linear time, inflate builds its tables in one pass, and the delta
  encoder rolls its fingerprint, each with the same bytes as before.
- `tools/wire-gaps-test.py` holds push, clone, ls-remote, fetch and clone
  memory to the pinned Git on every transport, a pelt clone's CPU to at most
  ten times the pinned Git's, and that clone's sync calls to Git's (Linux);
  its scale rows clone, fetch, push and serve 50,000 objects and i3's public
  history with Git's result under 64 MiB plus 1 KiB an object, and hold
  serving and den's own clone of 50,000 objects to at most 30 times Git's CPU;
  `tools/rev-parse-test.py` holds rev-parse. The oracle's `rev-parse` case is a parity row and
  `rev-parse-parseopt` keeps the strict not-yet witness.

### den clones itself

- Clone and fetch stream the fetch response to a temporary under
  `objects/pack` and index it there, as `git index-pack` does: no response,
  HTTP body or pack is held in memory, so a pack of any size crosses the wire
  (den#61). Deltas resolve depth-first from disk with the bodies on the walk's
  path bounded at 96 MiB; peak memory follows the largest object, not the pack.
- The whole-pack wire cap is gone; a failed write refuses by name
  and removes the temporary. Objects cap at 512 MiB, refused by name
  as `pack object size limit`, and the pack reader's per-object cap rises from
  16 MiB to the same value, so a clone checks out what it indexed.
- A clone keeps the received pack with its idx and reverse index (`.rev`),
  byte-identical to Git's, and so does a fetch of 100 objects or more; a
  smaller fetch becomes loose objects. The fetch asks for no
  thin pack, so every installed pack is self-contained. A plain local path
  clone loses its 128 MiB copy cap.
- A checkout holds one file's body at a time.
- `tools/large-pack-test.py` clones a pack over 128 MiB on every transport,
  under a hard address-space cap, and refuses an object over the cap; the
  live rows clone den's own repository and compare it with Git's.
- The live push row keeps the fixture's URL off every child's argv, checked
  against `/proc/<pid>/cmdline`: den reads a remote named in the environment,
  and the server's own advertisement replaces `git ls-remote`.
- The oracle runs its Git with `maintenance.autoDetach=false` and refuses an
  invocation whose automatic maintenance detaches: the field leg's
  intermittent commit rows were a snapshot catching the detached child's
  `objects/maintenance.lock` (den#66). The pinned environment is unchanged.

### smart HTTP

- Clone, fetch and push over smart HTTP and HTTPS: `info/refs` discovery,
  protocol v2 `ls-refs` and `fetch` POSTs, receive-pack push with the status
  report, leases, atomic pushes and side-band-64k. Accept discovery as direct
  v2 or as the matching `# service=` banner, flush and v2; refuse the dumb
  protocol, v0/v1 advertisements and mismatched banners by name.
- A bounded HTTP/1.1 client: Content-Length and chunked bodies, trailers,
  informational responses, persistent connections and named caps on header
  lines, blocks, fields and bodies. Each read's buffers and TLS records are
  freed when the read ends, so a body peaks at about three times its size.
- HTTPS over the standard library's public-PKI TLS client, pinned at wolf-std
  `d4a4d4c`: roots from `--tls-roots=PATH` or `DEN_TLS_ROOTS` (concatenated
  DER), host entropy, the UTC clock, SNI and name checks. No insecure mode;
  plain `http://` only for literal loopback addresses.
- Basic authentication from `DEN_HTTP_USER`/`DEN_HTTP_TOKEN` or a no-echo
  prompt, bound to the original origin; `credential.helper` and other `http.*`
  settings refused. Discovery follows up to five same-scheme redirects.
- A failed clone removes the directory it created, as Git does.
- ssh sends a plain program word bare, as Git does (`git-upload-pack '/path'`),
  so services that parse the command, such as GitHub's, accept it; any other
  `--upload-pack=`/`--receive-pack=` value stays quoted as a literal executable.
- `tools/check-http` joins the gate after the wire gate, with live github.com
  rows that SKIP by name without network.
- Keep test PKI out of the uploaded evidence, and check at the end of both gates
  that every uploaded file is readable by another user and holds no private key.

### daily use

- Plan remaining generated inputs before pruning, with a red-first runner
  regression for clients shared by reviewed and strict reports.
- Check the live SSH leg's host and fixture root against the explicit plan
  before any network access, keeping the earlier default when none is planned.
- Render fixed dates without a zone database and fall back to UTC for missing
  zones, preserving explicit stored offsets.
- Add short/full/no/terminal-auto history decorations, `log.decorate`, HEAD
  arrows, tags and remote-tracking refs in measured order, with the default
  terminal colour palette.
- Add local/global/file config set, add, unset, unset-all and replace-all,
  preserving unrelated bytes and modes under an exclusive atomic lock/rename.
  Keep system writes and unimplemented option families named refusals.
- Gate retained config bytes, terminal/pipe output, no-database containers and
  actual-checked config-writer units alongside the inherited regression suite.

### M1 loose objects

- Pin wolf 0.2.36, lupin 0.1.58 and the bundled std `78b9d3cb`;
  `den --version` names the wolf that builds it.
- Add algorithm-tagged OIDs, bounded loose-object read/write with independent
  checksum/framing/oid validation, and atomic no-replace publication.
- Preserve binary tree names, ordered parents, unknown multiline headers and
  message bytes through object parsers/builders.
- Add the measured init/hash-object/cat-file/mktree/commit-tree/mktag subset
  and write-tree over Git-written flat index v2; index writing remains deferred.
- Gate 57 exact parity rows, 28 named not-yet rows, two checked programs,
  external-client interop, corruption, races, failures and memory scaling.
- Reproduce measured invalid-UTF-8 commit repair at the CLI only; generic
  object APIs stay byte-preserving. Document unsupported features explicitly.

## M1 codec

- Add original RFC 1950/1951 inflate, Adler-32 and bounded lazy LZ77 encoding
  with stored/fixed/dynamic block selection. Support levels 0, 1 and default -1;
  refuse other levels and dictionaries by name. Enforce output limits and
  report stream consumption without swallowing following objects.
- Gate independent zlib/Git interop, all block/malformed classes, native,
  release and actual checked programs, deterministic fuzz and corpus size.
- Add named loose-object raw-byte/oid comparison while retaining exact
  comparison for every other repository artifact. No VCS command added.

## M0

- Pin wolf 0.2.35, lupin 0.1.56, bundled std and signed Git 2.56.0 oracle.
- Add explicit command refusals, surface probes, clean-room format map,
  reproducible corpus and byte-exact differential/review harness.
- Add tiered CI, a reproducible static-build tool and unpublished packaging
  drafts. No VCS command is implemented yet.
