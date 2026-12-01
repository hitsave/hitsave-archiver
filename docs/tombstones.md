# Duplicate records and tombstones

When two catalog records on archive.hitsave.org describe the same thing, keep the older record and
turn the newer one into a tombstone: a public placeholder page that points to the older record.
Never delete a public record.

The rule follows from how ARKs work. A record's ARK is its Omeka item id, so the ARK can never move
to another item. A public item is never deleted, because Omeka can't recreate an item with a chosen
id.

## Merge two records

1. Keep the older public record and its ARK. Merge the newer record's data into it with a
   full-item update, move its package media, and point its ledger row at the older record.
2. Turn the newer record into a tombstone:
   - keep it public, with its own ARK;
   - replace its values with a title, a short description of what happened, and
     `dcterms:isReplacedBy` linking to the older record;
   - remove it from all item sets;
   - remove it from the site.

## What a tombstone does

A tombstone's ARK still opens its page, which links to the record that replaced it. The tombstone
isn't assigned to the site, so it doesn't appear in browse, search or faceted browse.

## Take a tombstone off the site, or put it back

To take a tombstone off the site, set its `o:site` to an empty list in the same full-item update
that turns it into a tombstone. To put it back, restore the `o:site` value from the backup you took
before the update.
