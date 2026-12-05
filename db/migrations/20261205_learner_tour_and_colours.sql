-- Device tour and colour choices per learner.
--
-- Safe to run more than once. Adds two columns; changes no existing rows.

-- When the learner finished the device's first-time tour. Empty means the
-- tour plays the next time they sign in, on any device.
ALTER TABLE users ADD COLUMN IF NOT EXISTS tour_completed_at timestamptz;

-- The learner's screen colours, e.g. {"background": "blush", "shade": "peach",
-- "accent": "ocean"}. They follow the learner to every device.
ALTER TABLE users ADD COLUMN IF NOT EXISTS ui_prefs jsonb NOT NULL DEFAULT '{}'::jsonb;
