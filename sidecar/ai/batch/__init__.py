"""One-off jobs that run a model over a whole catalog and cache what it wrote in Node (run through app.py):
tagging library items (tag_items.py) and describing icons (describe_icons.py). The service reads the caches; it never
waits for these jobs."""
