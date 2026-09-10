/* Prose analysis off the main thread.

   A whole book or every book in the world is measured here so typing never
   stalls. The message is { id, chapters: [{ key, markdown }], options } and
   the answer { id, results: { key: result } }; manuscript-insights.js keeps
   the per-chapter cache and merges. */
/* global importScripts, AtlasProseAnalysis */
importScripts('prose-analysis.js');

self.onmessage = event => {
  const { id, chapters, options } = event.data || {};
  const results = {};
  try {
    for (const chapter of chapters || []) {
      results[chapter.key] = AtlasProseAnalysis.analyze(chapter.markdown || '', options || {});
    }
    self.postMessage({ id, results });
  } catch (error) {
    self.postMessage({ id, error: String(error && error.message || error) });
  }
};
