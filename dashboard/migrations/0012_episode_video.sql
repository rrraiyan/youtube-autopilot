-- The finished episode's file in the private storage (the same S3 storage as the explainers), so it can be watched here.
ALTER TABLE episodes ADD COLUMN video_key TEXT NOT NULL DEFAULT '';  -- episodes/<episode id>/<file>.mp4
