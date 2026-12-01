# Database migrations

One SQL file per change, named `YYYYMMDD_short_description.sql`, applied in
order. To apply one: open Supabase → SQL Editor, paste the file, run it,
then update `db/schema.sql` to match and commit both.

Write migrations so they are safe to run twice (`IF NOT EXISTS`,
`ADD COLUMN IF NOT EXISTS`), and never delete learner data in a migration
without a backup.
