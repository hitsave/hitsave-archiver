# How to add material to the HitSave archive and follow it through

This guide is for HitSave archivists. It shows you how to put a dump or other material into the
archive, follow it until it has a catalog record, and fix or publish that record. You don't need a
terminal for any of it.

The result of every upload is a row like this in the **ledger**, the archive's staff dashboard, with
a link to the new catalog record on [archive.hitsave.org](https://archive.hitsave.org):

![The Ledger page after searching for famitsu wave dvd 2008-12: two complete packages, each with a game key linking to its item page and admin and site links](images/archivist-guide/ledger-search.png)

## Before you start

You need three things. Ask an admin for any you don't have.

1. **Tailscale**, connected to the HitSave tailnet. The ledger is only reachable through it.
2. Your **`@hitsave.org` account** in Pocket ID, the HitSave staff login.
3. Access to the **HitSave shared drive** on Google Drive, or a **Wasabi** login for the
   `hitsave-incoming` bucket.

To check that you're set up, open [ledger.hitsave.org](https://ledger.hitsave.org) and sign in with
Pocket ID. You should see the Ledger page, with **Signed in as** and your email address in the top
bar.

If your browser says it can't find the site, connect Tailscale and try again. If it still can't,
tell an admin: some home routers and ad blockers hide addresses that only exist on the tailnet.

## How an upload becomes a catalog record

You put a folder in an inbox. Every 30 minutes the archive checks the inboxes, and for each new
folder it:

1. Waits until nothing in the folder has changed for **one hour**, so it never takes a half-finished
   upload.
2. Checks every file against the checksums in the folder's **sidecar**, the information file the
   dumping tool writes (only in the `redump` and `no-intro` inboxes).
3. Scans every file for viruses.
4. Packs the folder into a **package**: an archival folder that lists a checksum for every file.
5. Uploads the package to Wasabi, the permanent copy, and checks every uploaded file.
6. Adds the package to the ledger.
7. Creates a **private** catalog record on archive.hitsave.org. Only staff can see it until you
   publish it.
8. Moves your folder from the inbox to the `processed` folder.

A typical DVD dump takes about two hours from the end of its upload to a private catalog record.

## Choose the inbox folder

Google Drive and Wasabi have the same four inboxes. On Drive they're at the top of the HitSave
shared drive; on Wasabi they're folders in the `hitsave-incoming` bucket.

| Inbox | Put here | It must contain | The catalog title comes from |
|---|---|---|---|
| `redump` | Disc dumps made for [Redump](https://redump.info) | The Redump sidecar, `!submissionInfo.txt` | The title in the sidecar |
| `no-intro` | Cartridge dumps made for No-Intro, including Nintendo Switch carts | The No-Intro sidecar, `dumpinfo.txt`, or for a Switch cart the `Submission.xml` from the dumping tool | The game name in `dumpinfo.txt`; for a Switch cart, the folder name |
| `other-dumps` | Any other dump without a sidecar, such as a disc or install tree that wasn't dumped for Redump or No-Intro | Nothing extra | The folder name |
| `press-material` | Press kits and marketing material: press releases, screenshots, key art, trailers, EPKs | Nothing extra | The folder name, matched to the game on MobyGames |

Use `press-material` for a press kit, even one that came on a disc. The archive catalogs it as press
material: its record lists every file and folder, and MobyGames adds the publisher and developer.
In `other-dumps` it would be cataloged as a dump, and a dump's record hides its file list.

The archive can't verify files in `other-dumps` or `press-material`, because there's no sidecar to
check them against. It still scans them for viruses, records a checksum for every file, and
rechecks the Wasabi copy regularly.

Name each folder after what's in it, especially in `other-dumps` and `press-material`, where the
folder name becomes the catalog title. For press material, use the game's title, such as
`Devils On The Moon Pinball`, so the MobyGames match finds it. You can still
[fix a title](#fix-a-catalog-record) later.

`other-dumps` was called `others` until 18 December 2026.

## Add material from Google Drive

1. Open the HitSave shared drive, then the inbox you chose: `redump`, `no-intro`, `other-dumps` or
   `press-material`.
2. Create one folder for the dump and name it after the dump, for example
   `Famitsu Wave DVD 2008-12 Disc 2`.
3. Upload everything for that dump into the folder:
   - the image files, such as `.iso`, `.bin` and `.cue` for a disc, or the ROM or cart image
   - the sidecar (see [Choose the inbox folder](#choose-the-inbox-folder); none for `other-dumps`
     and `press-material`)
   - anything else you want kept with it, such as scans or dumping logs

   Subfolders are fine. A Switch cart, for example, usually has a `Scans` folder and a version
   folder such as `1.0.6`. The archive keeps every file and the folder structure.
4. Leave the folder alone. The archive starts on it once nothing in it has changed for an hour, so a
   slow upload is safe.

## Add material from Wasabi

1. In the Wasabi console, open the `hitsave-incoming` bucket, then the inbox you chose: `redump`,
   `no-intro`, `other-dumps` or `press-material`. The archive only watches these four; it ignores
   everything else in the bucket.
2. Upload one folder for the dump into it, for example `no-intro/Aka 1.0.6/`, with the same contents
   as for Drive.
3. Leave the folder alone. As on Drive, the archive starts once nothing has changed for an hour.

## Credit the person who donated the item

If someone donated the physical item, such as the disc, cartridge or tape, add their name to the
upload. The catalog record then shows it as **Donated by**.

1. Create a plain-text file named exactly `hitsave-submission.yaml`.
2. Put one line in it with the donor's name:

   ```yaml
   donor: Anthony Perkins
   ```

   For more than one donor, separate the names with commas:

   ```yaml
   donor: Anthony Perkins, Brock of Nostalgist's Archive
   ```

3. Upload the file into the dump's folder, next to the image files and the sidecar. Put it at the
   top of the folder, not in a subfolder, or the archive won't find it.

The archive reads only the `donor` line. The file can't change the title or anything else, and the
archive doesn't keep it in the package. When the catalog record appears, check that it shows
**Donated by** with the right name.

A few things that trip people up:

- Write each name without commas, for example `John Smith`, not `Smith, John`. The archive treats a
  comma as the start of the next name.
- Save the file as plain text. In TextEdit, choose **Format › Make Plain Text** first. Windows can
  hide a `.txt` on the end of the name, so check that the file isn't called
  `hitsave-submission.yaml.txt`.
- If you forget the file, you can add the donor afterwards on the correction page; see
  [Fix a catalog record](#fix-a-catalog-record).

## Follow your package in the ledger

1. Open [ledger.hitsave.org](https://ledger.hitsave.org). The **Ledger** page lists every package,
   newest first.
2. Type words from the title into the search box and click **Search**, for example
   `famitsu wave dvd 2008-12`. The words can be in any order, and capitals and punctuation don't
   matter. The start of a word is enough: `famit` finds `famitsu`. You can also search for a catalog
   item number, a status such as `quarantine`, or a system such as `playstation`.
3. Read the **Status** column:

   | Status | What it means | What to do |
   |---|---|---|
   | `registered`, `scanning`, `building_bagit`, `uploading_package` | The archive is still working on it. | Wait. |
   | `complete` | The package is safely on Wasabi, and the archive has moved your folder to `processed`. | Check the catalog record (next step). |
   | `quarantine` | The archive stopped it on purpose: it found a virus, the files broke the content rules, or someone quarantined it. The **Error** column says which. The archive uploaded nothing. | Read the reason. Tell an admin straight away about a virus. |
   | `failed` | Something went wrong, for example during the upload. The **Error** column says what. | Tell an admin. |

4. Click the package's game key to open its **item page**. It shows everything the ledger knows
   about the package, the full error if there is one, whether its catalog record is public, and the
   actions for the record.
5. When the status is `complete`, click **Public page** or **Omeka admin** on the item page (or
   **site** / **admin** on the ledger row) to open the catalog record, and check its title and
   description.

The **Health** page shows the same packages from the other side: counts by status, and an
**Attention queue** of every package that needs someone, such as failed packages, complete packages
without a catalog record, and packages held for review. Quarantined packages aren't in it, because
someone already decided about them; click the `quarantine` chip to see them. Below it, **Intake
failures** lists packages the archive rejected before they reached the ledger. If both lists are
empty, nothing needs you.

![The top of the Health page: counts by status and the flags that need attention](images/archivist-guide/health-summary.png)

### If your package doesn't appear

If a package doesn't appear in the ledger, the archive probably rejected it before it got that far.
The **Health** page lists rejected packages, with the reason, under **Intake failures** at the
bottom. The usual reasons are:

- A file doesn't match the checksums in the sidecar, often because the upload was cut short.
- The sidecar is missing.
- The dump is in the wrong inbox. The reason then says where it belongs, for example
  `this looks like a No-Intro dump: move it to no-intro/`.

To fix it, correct the folder in the inbox: upload the damaged file again, add or replace the
sidecar, or move the folder to the right inbox. The archive notices the change and tries again on
its own; it doesn't retry a folder that hasn't changed. The list updates after every inbox check,
so a fixed package drops off within about 30 minutes after the archive takes it in.

### If a complete package has no catalog record

Many discs were catalogued by hand, with photos and a link to their redump.info page, before anyone
dumped them. When a dump arrives for one of those discs, the archive keeps the dump safe on Wasabi
but doesn't create a second catalog record. Instead, it holds the package for review:

- The package is `complete`, with no catalog item number.
- **block_reason** says `catalog_match`.
- The **Error** column names the existing record, for example
  `Not registered in Omeka: item 16396 (…) already describes redump.info disc 58251`.
- The package is in the **Attention queue** on the **Health** page.

Tell an admin. They decide whether to add the dump to the existing record or to give it a record of
its own. The archive doesn't try again on its own.

## Leave the inbox and processed folders to the archive

When a package reaches `complete`, the archive moves its folder from the inbox to
`processed/` plus the inbox's name, such as `processed/other-dumps`, on Drive or Wasabi, wherever it
came from. So an inbox holds only folders that are waiting or that need attention.

- Don't move folders into `processed` yourself. The archive never picks up a folder from there.
- Don't delete anything in `processed`. Those folders are the contributors' originals.
- Don't delete a folder whose package is in `quarantine`. Tell an admin instead; the archive
  doesn't retry quarantined packages.

## Fix a catalog record

Every row in the ledger links the game key to the package's item page, plus **admin**, which opens
the record in the Omeka admin, and **site**, which opens the public page. Everything that changes
the record (correct, publish, hide, quarantine) is on the item page.

To fix a title or other details:

1. Open the package's item page and click **Correct metadata**. The **Correct catalog metadata**
   page opens with the fields filled in with what the catalog has now.

   ![The Correct catalog metadata form for the Final Fantasy VII Advent Children trailer disc, filled in with its current title, description, developers, publishers and Donated by: Anthony Perkins](images/archivist-guide/correct-form.png)

2. Change only what's wrong. Fields you leave as they are stay unchanged.
   - **Title**
   - **Alternative titles**: other names people search for, such as an old spelling, one per line.
     To remove them all, empty the box.
   - **MobyGames links**: the address of the right game on [MobyGames](https://www.mobygames.com).
     What you enter replaces the MobyGames links the record has now. The developers and publishers
     then change to the ones MobyGames lists for that game, unless you change them here too. The
     ledger's MobyGames match, with its title and release date, changes to the new game as well.

     A record that holds several versions of a game, such as the Wii, PSP and DS versions, can link
     each version's MobyGames page. Put one link on each line, after the version's name:

     ```
     Wii: https://www.mobygames.com/game/…
     PSP: https://www.mobygames.com/game/…
     DS: https://www.mobygames.com/game/…
     ```

     The public page shows the version's name, then its full address as the link. The developers
     and publishers become those of all the links together. The first link is the ledger's MobyGames
     match. Add a link only once per MobyGames page: if MobyGames lists two versions on one page,
     link it once.
   - **Description**
   - **Developers** and **Publishers**, separated by commas. To remove them all, empty the box.
   - **Donated by**: who donated the physical item, separated by commas. To remove them all, empty
     the box.
3. If the archive linked the wrong MobyGames game and there's no right one, tick **Remove the
   MobyGames match**. That removes the MobyGames link and what came with it: the release date, the
   MobyGames rights statement and, unless you changed them here, the developers and publishers. For
   press material it also puts back the description from the press kit, unless you changed it here.
4. Under **Notes kept with the package** you can add a **Correction summary** (the ledger adds your
   email address) and the **Former title**, if it isn't the current one.
5. Leave **Update the package's details on Wasabi when the title or MobyGames link changes** ticked,
   so the copy of the details stored with the package on Wasabi matches the catalog.
6. Click **Review changes**. The next page lists each change as **Now** and **After**, and anything
   else that will happen. Click **Back to edit** to fix something. If you changed the title, click
   **Keep the old title as an alternative title** so that searches for it still find the record.
7. Click **Apply correction**. Under the button, the ledger shows each step as the correction
   runs, such as **Step 2 of 4: Updating the record in Omeka**, and then the result. It usually
   takes under a minute. You can leave the page: the correction carries on.

If someone else changes the record in the catalog while you're working on it, nothing is saved:
the form comes back with their changes filled in and yours kept, so you can check it and review
again. If the page says it couldn't read the item from Omeka, try again in a minute, and ask an
admin if it keeps happening.

## Review hidden records

New catalog records start out hidden. **Review** in the ledger's menu goes through the hidden
records of preserved packages one at a time, oldest first, so you can check each one before it
appears on the public site. The chips at the top narrow the queue by how the MobyGames match went:
a **MobyGames match** is usually quickest to check; **ambiguous** and **no MobyGames match** need a
closer look.

Each record shows its title, MobyGames link, developers, publishers and description as the catalog
has them now. **Omeka admin** opens the record there if you want to look at the files. A record
with more than one package lists them all (folder, date added, file count, size), because
publishing makes every package public. Damaged files from all its packages show above the buttons,
with a Package column saying which package each file is in.

- **Publish and next** puts the record on the public site and shows the next one. A green line
  confirms it; a red one says why it failed, and the same record stays on screen.
- **Skip** leaves it hidden and moves on; skipped records come round again.
- **Correct…** opens the correction form; when the correction is done, **Back to this record in
  the review queue** brings you back to the same record, now with the corrected details.
- **Quarantine…** takes it out of the archive (see
  [Quarantine a catalog record](#quarantine-a-catalog-record)); afterwards **Back to the review
  queue** continues with the next record.

The list of hidden records is refreshed every few minutes, so records published or hidden in the
Omeka admin show up (or drop out) shortly after.

## See and change every package on a record

A package's ledger page has a **Packages on this record** panel. It lists every package on the
same catalog record, oldest first: its folder, when it was added, its file count and size, and its
state, which is one of these:

- **Public**: it shows on the public site, if the record is public too.
- **Hidden**: it doesn't show, for example a new package held for review.
- **quarantine**, with the reason: it was taken out of the archive.

Each package has its own buttons:

- **Publish** or **Hide** changes only that package. The record and its other packages stay as they
  are. This is the same change as **Publish package** in Review → New packages, so you don't need
  to find the package in the queue.
- **Quarantine…** opens the quarantine form with that package ticked.
- **Release from quarantine** (admins only) puts a quarantined package back, hidden.

## Review new packages

A record can hold more than one package, for example two press kits for the same game. When a new
package is added to a record that is already public, the package stays hidden until someone checks
it. **Review → New packages** lists these packages one at a time, oldest first, along with packages
an admin released from quarantine. The record and its published packages stay on the public site
meanwhile.

Each entry shows the record's title, the new package (its folder, when it was added, its file count
and size), the packages already public on the record, and the new package's damaged files, if it has
any. **See this package in the Omeka admin** opens the new package there; the public page shows only
published packages.

- **Publish package and next** makes only this package public and shows the next one.
- **Skip** leaves it hidden; skipped packages come round again.
- **Correct the record…** opens the correction form for the item's metadata; afterwards **Back to
  this record in the review queue** returns to the same package.
- **Reject this package…** asks why it doesn't belong, then quarantines only this package. The
  record and its other packages stay as they are.

Publishing or hiding the whole record (the item page's visibility button, or **Publish and next** on
a hidden record) changes all its packages, including any new package still waiting here. Publishing
leaves quarantined packages hidden.

## Rights and access on a catalog record

Every catalog record shows two fields that the archive fills in:

- **Rights**: [In Copyright](http://rightsstatements.org/vocab/InC/1.0/), a standard statement from
  RightsStatements.org. Almost everything we hold is still under copyright, so every record gets
  it.
- **Access Rights**: whether the public can see the files.
  - **Public**: press material. Anyone can view the files.
  - **Not public, request access if needed**: dumps. The disc image is never shown.
  - **Disc contents public**: a dump whose disc contents are shown. The archive changes this when
    someone publishes or hides the contents on the ledger's Disc contents page.

### Use Educational Use Permitted only with the developer's permission

A few press kits came from the developers themselves, who told us people may use them for
teaching and research. Only for those, change the Rights value by hand:

1. Open the record in the Omeka admin and click **Edit**.
2. In **Rights**, replace the In Copyright link with
   `http://rightsstatements.org/vocab/InC-EDU/1.0/` and label it
   `In Copyright - Educational Use Permitted`.
3. Click **Save**.

The archive never replaces a RightsStatements.org value that is already on a record, so your
change stays. Don't use this statement for material the rights holder didn't give us permission
for: a press kit sent to journalists isn't permission for educational use.

## Publish or hide a catalog record

New catalog records are private. The item page shows whether a record is **Public** or **Private**
right now. When you've checked a record, click **Publish** on its item page and confirm; the record
appears on the public site straight away. Click **Hide** to make it private again. A green line at
the top of the page confirms the change; a red one says why it failed. Neither button changes the
package on Wasabi.

If the item page says **Unknown**, the ledger couldn't ask the catalog; both buttons are shown, and
the line at the top still tells you whether the change worked.

## Move a package to another record

Move a package when it's on the wrong record, for example a folder for *Blade II: The Return of
Evil* that the archive matched to *Blade 2* by its title.

1. Find the record the package belongs on, and note its item id: the number in its ARK
   (`ark:/78322/44530` is item 44530) or in its Omeka admin link. If there's no such record yet,
   ask an admin to create one first.
2. Open the package's item page in the ledger and click **Move to another item…**.
3. Enter the item id, ARK or Omeka link, and click **Review the move…**. The ledger shows both
   records, the packages each one keeps or already has, and whether the moved package will be
   public or private.
4. If the old record would be left with no package, tick the box to confirm that. The record stays,
   empty: correct it or ask an admin to remove it.
5. Click **Yes, move it**. Under the button, the ledger shows each step of the move and then the
   result.

The package takes the visibility of the record it moves to. On a public record that already has a
package, it stays hidden until someone checks it in [Review new packages](#review-new-packages).
The files on Wasabi don't change, and neither do the titles and descriptions of the two records:
use [Fix a catalog record](#fix-a-catalog-record) on either one afterwards if it needs new ones.

The ledger can't move a quarantined package or a disc with a disc-contents package.

## Quarantine a catalog record

Quarantine a record, or some of its packages, that shouldn't be in the public archive, for example
press material that isn't press-kit material, or images with meaningless names.

1. Open the package's item page and click **Quarantine…**.
2. If the record has several packages, tick the ones to quarantine, or all of them for the whole
   record. The form lists each package's folder, date, size and first files.
3. Choose a reason in **block_reason**, or leave `curation_review` if none fits, and write a
   **Curation note** that explains why. The note is required, and the ledger adds your email
   address to it.
4. Click **Quarantine…**. The ledger lists what it's about to quarantine, with your reason and note.
   Check that the list is right, then click **Yes, quarantine**.

The ledger status of each package you quarantine changes to `quarantine`, and the package is removed
from its catalog record, so nobody sees it there, staff included. The record and its other packages
stay as they are. If you quarantine the whole record or its last package, the record disappears from
the public site too.

A private record keeps its place in Review → Hidden records after you quarantine one of its
packages, and the review card lists the quarantined package. The quarantined package's item page
still has the record's **Publish** button while the record has another complete package, so you
can quarantine the bad package first and then publish the record. Publishing never includes a
quarantined package.

The package itself stays on Wasabi, and the ledger keeps its row, so a release can put it back.
A disc with a disc-contents package is the exception: its packages stay on the record, hidden.

### Release a package from quarantine

Only an admin can release a package. If you aren't one, ask an admin to follow these steps:

1. Open the quarantined package's item page. The `quarantine` status chip on the ledger's front page
   lists them all.
2. Click **Release from quarantine** and confirm.

The release takes up to a minute, and the ledger shows each step under the button. The package goes back on its catalog record, its status changes
back to `complete`, and the ledger clears the quarantine reason and note. The package stays hidden
from the public site until someone publishes it: a hidden record is
back in **Review**, and a package on a public record is under **Review → New packages**. To release
a whole record, release each of its packages.

Packages that the archive blocked at intake, for a virus or for filenames against the content
policy, have no release button, because the archive never stored them.

## What's in a package

Each package is a folder on Wasabi in [BagIt](https://www.rfc-editor.org/rfc/rfc8493), a standard
archival format, for example:

```text
dumps/Redump/DVD-Video/Coverdiscs/F/famitsu-wave-dvd-2008-12-gatsugou-tokubetsu-furoku-01a136e7-…/
├── data/                          the files exactly as uploaded, folder structure kept
├── manifest-sha256.txt            a checksum for every file in data/
├── tagmanifest-sha256.txt         checksums for the files below
├── bag-info.txt                   package id, source, date packed, size
└── metadata/
    ├── submission.json            where the material came from and when the archive took it in
    ├── inventory.json             every file: path, size, checksum, file type
    ├── premis/                    records of what the archive did to the package
    ├── catalog/                   dated copies of the catalog record (see the addendum)
    └── hitsave/                   preview images and thumbnails for the catalog viewer
```

Where the archive stores each kind of material:

| Material | Wasabi location |
|---|---|
| Redump dumps | `hitsave-dumps` › `dumps/Redump/` › system › category › first letter › package |
| No-Intro dumps, including Switch carts | `hitsave-dumps` › `dumps/No-Intro/` › system › first letter › package |
| Material from `other-dumps` | `hitsave-dumps` › `dumps/Others/` › first letter › package |
| Press material, from `press-material` or the press share | `hitsave-press-material` › `press-material/` › first letter › package |

The package name is the title in lowercase with dashes, plus a unique code, for example
`famitsu-wave-dvd-2008-12-gatsugou-tokubetsu-furoku-01a136e7-6b05-7754-a838-5cf2d5be15e5`.

## How the archive checks your material

Before the archive preserves a package:

| Check | What it catches | If it fails |
|---|---|---|
| **Upload finished**: nothing changed for one hour | Uploads still in progress | The archive waits and checks again. |
| **Sidecar checksums**: size, MD5, SHA-1 and CRC32 of every file (`redump` and `no-intro`) | Damaged or incomplete files, or the wrong sidecar | The package never reaches the ledger and appears under **Intake failures** on the Health page; see [If your package doesn't appear](#if-your-package-doesnt-appear). |
| **Virus scan** of every file | Known malware | Status `quarantine`; nothing uploaded. |
| **Content rules** | Image collections with meaningless or tag-style file names, typical of image-board downloads | Status `quarantine`; nothing uploaded. |
| **Package check** | Files that went missing or changed while the archive packed them | Status `failed`. |
| **Upload check**: size and checksum of every file on Wasabi | Damaged uploads | Status `failed`; the archive tries again on the next run. |

After the archive preserves a package, it keeps checking it:

- **Every night** it downloads a batch of packages from Wasabi and recomputes every checksum, to
  catch damage. It checks each new package on its first night, and every package again about every
  90 days. A failed check shows as a failed job on the ledger's **Windmill runs** page; tell an
  admin straight away.
- **Every night** it backs up the ledger.
- **Every night** it deletes working copies on its own servers, but only for packages whose Wasabi
  copy it has checked. Wasabi is the copy that lasts.

## If a preserved file is damaged or lost

Every package on Wasabi has a second copy in Amazon S3 Glacier Deep Archive, at AWS. The
archive's scripts can't change or delete that copy, and it keeps the earlier version of a changed
or removed file for a year. Your package's ledger page shows **Second copy** with the date it was
copied, or `none yet`.

Report a problem straight away if:

- a Wasabi check fails, which shows as a failed job on the ledger's **Windmill runs** page;
- a file is missing from a package, or a catalog page can't show a file it showed before;
- you changed or removed something on Wasabi by mistake.

To report it, open the package's ledger page, describe the problem under **Problems and
restores**, and click **Report a problem**. Say which files you know are affected and what you
saw. The report shows on the package's page and on the ledger's **Restores** page, where the
admins see it. Don't upload, rename or delete anything on Wasabi to fix it yourself, because that
can replace the version the admin needs.

The admin starts a restore from the same page. The archive first checks every file on Wasabi and
restores only the ones that are missing or corrupted. Deep Archive keeps files offline, so a
repair takes 2 to 3 days, or about a day when it's urgent. You can follow its progress on the
package's page. The admin's steps are in [restore-from-glacier.md](restore-from-glacier.md).

A file that was already damaged when the archive received it is the same in the second copy, so a
restore doesn't fix it. See [Damaged files](damaged-files.md) for how an intact copy replaces it.

## Addendum: the catalog record kept in each package

Each package keeps its own copy of its catalog record, so the package still says what it is if the
catalog on archive.hitsave.org is ever lost. You don't need to do anything for this to happen.

The copies are in the package's `metadata/catalog/` folder on Wasabi, one file per copy, named
after the time it was made, for example `catalog-20261111T053012Z.json`. Each copy holds:

- every field of the record: title, description, developers, publishers, Donated by, rights
  statement, access, region, format, shelf location and the rest
- the record's ARK and whether it's public or hidden
- the item sets and template, by name
- for a link to another record, such as a publisher, that record's ARK and title
- a short note at the top that explains the file to someone who has never seen the catalog

**When a copy is made:** every night at 05:30 UTC the archive compares each record with the
newest copy in its package. If the record changed, it adds a new copy. It doesn't matter where the
change was made: the ledger's **Correct metadata** page, the Omeka admin, or a script. A change
reaches the package by the next morning. A new package gets its first copy the night after its
catalog record appears.

**Old copies stay.** A new copy goes next to the older ones and never replaces them, so the folder
shows what the record said at each point. The newest file is the current record. Each new copy
also gets a record in `metadata/premis/` that lists which fields changed.

**Hidden fields are included.** A copy holds staff-only fields too, such as the link to the package
on Wasabi, marked `"public": false`. The catalog viewer never shows anything from
`metadata/catalog/`, so the public can't see these files.

**What the copies don't hold:** item set pages, site pages, the theme and images uploaded straight
to the catalog. Those exist only in the catalog's own backups.

If the nightly job fails, it shows as a failed `sync_catalog_snapshots` job on the ledger's
**Windmill runs** page. Tell an admin. The next night's run picks up anything the failed run missed.
