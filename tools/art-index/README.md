# Museum visual index updater

The `Update museum visual index` GitHub Actions workflow runs weekly on Wednesday at 10:43 UTC, can also be started manually, and runs when its indexing code or curated source list changes on main. It publishes public JSON data to the separate `art-index` branch. It does not change wallpaper source files on `main`.

The job enumerates Cleveland painting pages and Met painting searches by department, validates museum rights and image metadata with the gallery schema, and computes real image features with CLIP ViT-B/32 and DINOv2 ViT-S/14. Unchanged cached features are reused. New or changed images are processed in the build job, using two CPU threads. No neural network runs in Wallpaper Engine.

The v2 records also carry an optional `toneBrightness` value from 0 to 255, measured from the artwork pixels before model padding. The Windows app classifies scores below 128 as dark. The workflow reuses matching cached previews and backfills at most 256 older vector-only records from their sources per run. Coverage is reported as `brightnessIndexed`. The v1 publication keeps its existing schema and endpoints.

For works without a documented museum or reviewed style, v2 first tries to match the work in Wikidata by its Met object ID, Cleveland accession number, or Art Institute of Chicago object ID. It publishes `workMovements` with `workStyleWikidata`. Otherwise it can publish `artistMovements` with `artistStyleWikidata`. Artist lookup uses the ID supplied by The Met. A cross-collection match requires one unique museum-linked ID, the same normalized artist name, and shared artist nationality. Wikidata movement dates constrain the candidates where available. Several applicable movements can be retained for one work. The reviewed Neo-Impressionist interval for Camille Pissarro comes from [The Met's Impressionists bulletin](https://resources.metmuseum.org/resources/metpublications/pdf/Impressionists_in_the_Metropolitan_The_Metropolitan_Museum_of_Art_Bulletin_v_27_no_1_Summer_1968.pdf). Cached work and artist profiles allow offline builds and reuse across runs. The v2 manifest reports `workStylesIndexed` and `artistStylesIndexed` separately.

Painting highlights designated by The Met and the Cleveland Museum of Art join the curated collection under their existing museum IDs. Marking an already indexed work as a highlight reuses its cached image features. Additional curated public-domain world masterpieces live in `bootstrap/masterpieces.json`; source and image URLs are explicitly reviewed. They enter the v2 index only after image inference succeeds. The legacy v1 publication excludes their new IDs so existing clients can continue reading it.

The bootstrap contains 3,430 public museum records and their previously computed image features, including all 391 starter artworks. Both encoders use FP32 inference; the initial INT8 CLIP variant was replaced after independent checks found CPU-dependent differences. It contains no private image, personal folder path, credential, model weight or executable. The two model downloads are pinned by revision and verified against SHA-256 hashes in `run.py`. A manual `verify_only` workflow run independently recomputes two real museum images on the runner and checks them against the bootstrap before publishing.

The initial complete Cleveland scan accepted 3,331 paintings out of 3,907 records. Met searches enumerated 14,423 candidates. Local access and the first GitHub job encountered HTTP 403, leaving incomplete metadata coverage. The first job successfully analyzed 45 additional works and published 3,430 indexed images. Subsequent scans pace Met requests at one per second with at most two pending workers, stop on 403/429, and resume from saved raw records. A cold complete scan can take several hours; weekly runs reuse the cache when available. The job reports incomplete coverage when upstream collection or image analysis fails; a candidate is not described as indexed before its image has been processed. Existing valid records are retained during source failures. Build caches are saved even when a job fails.

New runs reserve time before the six-hour Actions limit: metadata collection defers uncached records after about one hour, and new image work is deferred after 4.5 hours from startup. These are approximate safety budgets, not hard guarantees against slow operations or runner termination. Deferred records are reported as pending; the next scheduled run resumes from the saved cache. A cancelled or forcibly terminated runner may not complete its cache-save step.

If Cleveland pagination becomes inconsistent or fails, the last complete Cleveland snapshot is retained, the error is reported, and Met collection continues independently.

Run from the repository root:

```sh
python -m pip install -r tools/art-index/requirements.txt
python tools/art-index/run.py --publish-dir index-publication
```

`--offline` verifies a warm cached build without museum or image network requests. Build caches live in `tools/art-index/cache/` and are excluded from Git.

The public branch holds a legacy manifest and a separate `v2/manifest.json`, with SHA-256-named JSON and gzip data. Each publisher retains the immediately previous payload. If the legacy format grows beyond its size limit, its prior manifest is retained while v2 continues to advance. Unchanged contents keep the current manifest. The wallpaper verifies the manifest, hash, size, record IDs and allowed museum image hosts before replacing its working index, and caches one validated version. This branch distributes data only; no external JavaScript is executed. Private API keys are not required.

Public index endpoint: https://raw.githubusercontent.com/alexmolty/Classical-Gallery/art-index/manifest.json

Full-vector index endpoint: https://raw.githubusercontent.com/alexmolty/Classical-Gallery/art-index/v2/manifest.json

The publication retains the original manifest URLs embedded by older clients. Keep the previous repository name reserved for GitHub's compatibility mapping.


Failed Met records remain queued independently of the metadata watermark. Transient retries back off up to 56 days. Missing images and records (404/410) are checked again after 28 days. Cache eviction can reset retry history. A second inference pass runs only when preview overrides change.
