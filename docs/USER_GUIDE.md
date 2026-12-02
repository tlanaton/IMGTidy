# User guide

## First use
Choose a library location with enough space for thumbnails and AI embeddings. Keep the library separate from original images and make regular backups. Use **+ Add** to register a folder or each immediate subfolder separately; indexing traverses registered folders recursively. Select folders or All folders and use **Index new images** to process missing or changed entries. Background is the gentle indexing profile; use Balanced or Maximum Performance when appropriate. Pause indexing when editing if necessary. Automatic editor detection is optional.

## Find images
Type a description, choose OpenCLIP, SigLIP 2 or Both models and run a search. A negative description lowers the ranking of unwanted concepts. Drop or choose an example image in Search by Image, or use the colour picker and its search control. Search quality depends on model coverage and image content. Clear the search to return to browsing. Adjust results per page, thumbnail size and details to suit your screen.

Open launches the original using Windows file associations. Double-click a thumbnail to preview inside IMGTidy. Drag originals to Explorer or a compatible editor; Used marks help track previously used images. Right-click a folder to reset Used markers or choose **Remove folder** to untrack it without deleting originals. Stop indexing first. Use Settings → **Forget deleted images** to reclaim its cached previews and AI data, or re-add and scan before cleanup to reuse unchanged records. Other registered folders that include the same files recursively remain tracked. With comparison open, Alt-drag exports natively rather than assigning a comparison slot.

## Duplicate review
Switch to Duplicates and choose exact, perceptual or AI matching. Folder/search scope affects candidates. Exact matching compares file hashes; visual and AI modes are approximate. Adjust similarity, inspect groups, and compare originals. Best quality is a heuristic, not proof of superiority. Not duplicate exclusions are reversible. Select all except Best quality only after inspecting candidates. Confirmed deletion targets the Windows Recycle Bin; changed originals are refused. Do not use duplicate review as a substitute for a backup.

## Compare images
Use the comparison dock for up to three originals. Drag images into slots, zoom and pan, toggle synchronisation, and choose fit or 100%. Find similar images can use the comparison references together.

## Storage and formats
Settings provides cache size, quality and maintenance controls and coordinated library relocation. Close other library users and back up before moving storage. Cache trimming affects previews, not originals. Supported common raster formats include JPEG, PNG, WebP, BMP, TIFF, GIF, ICO and AVIF; PSD previews depend on decoder support. Optional HEIC/HEIF and RAW decoders can be installed in Settings. Basic SVG support uses resvg_py and defusedxml binary wheels, with a 1 MiB input limit and 2048-pixel output cap. External resources, embedded images, scripts, CSS and gradients are unsupported. Use trusted SVG files only. Failed images can be inspected and retried through Settings.

## Keyboard controls
- Enter in AI query fields: search.
- Enter on a focused image tile: internal preview.
- Escape: close internal viewer or comparison dock.
- Ctrl+A outside text inputs: select results; in duplicate mode selects non-best candidates.
- Delete or Backspace outside text inputs: start deletion confirmation for selected images.

Always verify the selection before confirming deletion.
