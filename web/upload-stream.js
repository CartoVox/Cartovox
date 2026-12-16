/* Streamed chunked binary file uploads with incremental SHA-256, progress,
   resume after dropped chunks, and cancel cleanup (IM-1 Part A).
   Never uses FileReader.readAsDataURL; slices File/Blob in ~8 MB chunks. */
(function (root, factory) {
  'use strict';
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasUploadStream = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  const DEFAULT_CHUNK_BYTES = 8 * 1024 * 1024;
  const MAX_RETRIES = 3;

  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  /* Pure-JS incremental SHA-256 (FIPS 180-4) so a 1+ GB file can be hashed
     chunk-by-chunk with constant memory on http://127.0.0.1 in Chromium,
     WebKit and Node without holding the full file in RAM. */
  const K = new Uint32Array([
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
  ]);

  function createSha256() {
    let h0 = 0x6a09e667, h1 = 0xbb67ae85, h2 = 0x3c6ef372, h3 = 0xa54ff53a;
    let h4 = 0x510e527f, h5 = 0x9b05688c, h6 = 0x1f83d9ab, h7 = 0x5be0cd19;
    const block = new Uint8Array(64);
    const w = new Uint32Array(64);
    let blockLen = 0;
    let totalLo = 0;
    let totalHi = 0;

    function compress(buf, off) {
      for (let i = 0; i < 16; i += 1) {
        const j = off + i * 4;
        w[i] = ((buf[j] << 24) | (buf[j + 1] << 16) | (buf[j + 2] << 8) | buf[j + 3]) >>> 0;
      }
      for (let i = 16; i < 64; i += 1) {
        const v0 = w[i - 15];
        const s0 = ((v0 >>> 7) | (v0 << 25)) ^ ((v0 >>> 18) | (v0 << 14)) ^ (v0 >>> 3);
        const v1 = w[i - 2];
        const s1 = ((v1 >>> 17) | (v1 << 15)) ^ ((v1 >>> 19) | (v1 << 13)) ^ (v1 >>> 10);
        w[i] = (w[i - 16] + s0 + w[i - 7] + s1) >>> 0;
      }
      let a = h0, b = h1, c = h2, d = h3, e = h4, f = h5, g = h6, h = h7;
      for (let i = 0; i < 64; i += 1) {
        const S1 = ((e >>> 6) | (e << 26)) ^ ((e >>> 11) | (e << 21)) ^ ((e >>> 25) | (e << 7));
        const ch = (e & f) ^ (~e & g);
        const temp1 = (h + S1 + ch + K[i] + w[i]) >>> 0;
        const S0 = ((a >>> 2) | (a << 30)) ^ ((a >>> 13) | (a << 19)) ^ ((a >>> 22) | (a << 10));
        const maj = (a & b) ^ (a & c) ^ (b & c);
        const temp2 = (S0 + maj) >>> 0;
        h = g; g = f; f = e; e = (d + temp1) >>> 0;
        d = c; c = b; b = a; a = (temp1 + temp2) >>> 0;
      }
      h0 = (h0 + a) >>> 0; h1 = (h1 + b) >>> 0; h2 = (h2 + c) >>> 0; h3 = (h3 + d) >>> 0;
      h4 = (h4 + e) >>> 0; h5 = (h5 + f) >>> 0; h6 = (h6 + g) >>> 0; h7 = (h7 + h) >>> 0;
    }

    function update(bytes) {
      const data = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
      const len = data.length;
      if (!len) return;
      const nextLo = (totalLo + len) >>> 0;
      if (nextLo < totalLo) totalHi = (totalHi + 1) >>> 0;
      totalLo = nextLo;

      let pos = 0;
      if (blockLen > 0) {
        const need = Math.min(64 - blockLen, len);
        block.set(data.subarray(0, need), blockLen);
        blockLen += need;
        pos += need;
        if (blockLen === 64) {
          compress(block, 0);
          blockLen = 0;
        }
      }
      while (pos + 64 <= len) {
        compress(data, pos);
        pos += 64;
      }
      if (pos < len) {
        block.set(data.subarray(pos), 0);
        blockLen = len - pos;
      }
    }

    function hex() {
      const bitHi = ((totalHi << 3) | (totalLo >>> 29)) >>> 0;
      const bitLo = (totalLo << 3) >>> 0;
      const tail = new Uint8Array(blockLen < 56 ? 64 : 128);
      tail.set(block.subarray(0, blockLen), 0);
      tail[blockLen] = 0x80;
      const dv = new DataView(tail.buffer);
      dv.setUint32(tail.length - 8, bitHi, false);
      dv.setUint32(tail.length - 4, bitLo, false);
      compress(tail, 0);
      if (tail.length === 128) compress(tail, 64);
      const words = [h0, h1, h2, h3, h4, h5, h6, h7];
      return words.map(v => v.toString(16).padStart(8, '0')).join('');
    }

    return { update, hex };
  }

  function formatMegabytes(bytes) {
    const mb = Number(bytes || 0) / (1024 * 1024);
    const formatted = mb >= 100 ? String(Math.round(mb)) : mb.toFixed(1);
    return globalThis.AtlasInterfaceLanguage?.decimal?.(formatted) ?? formatted;
  }

  function progressText(filename, uploadedBytes, totalBytes, phase = 'uploading') {
    const name = String(filename || 'file');
    if (phase === 'verifying') {
      return t('Verifying {name}…', { name });
    }
    const pct = totalBytes > 0 ? Math.min(100, Math.round((uploadedBytes / totalBytes) * 100)) : 0;
    return t('Uploading {name} · {percent}% ({loaded} / {total} MB)', {
      name,
      percent: pct,
      loaded: formatMegabytes(uploadedBytes),
      total: formatMegabytes(totalBytes),
    });
  }

  async function readSliceBuffer(blob) {
    if (typeof blob.arrayBuffer === 'function') {
      return await blob.arrayBuffer();
    }
    if (typeof FileReader !== 'undefined') {
      return await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result);
        reader.onerror = () => reject(new Error(t('The browser could not read that file.')));
        reader.readAsArrayBuffer(blob);
      });
    }
    throw new Error(t('The browser could not read that file.'));
  }

  /* The server's own sentence in the reader's language (world/ui_text.py). */
  const said = (data, fallback) => globalThis.AtlasInterfaceLanguage?.say?.(data?.i18n?.error, data?.error)
    || data?.error || fallback;

  const pause = ms => new Promise(resolve => setTimeout(resolve, ms));

  async function parseJsonSafe(response) {
    try {
      return await response.json();
    } catch (_error) {
      return null;
    }
  }

  async function cancelUpload(uploadId, fetchFn = globalThis.fetch) {
    if (!uploadId || typeof fetchFn !== 'function') return false;
    try {
      const response = await fetchFn(`/api/uploads/${encodeURIComponent(uploadId)}`, {
        method: 'DELETE',
      });
      return Boolean(response?.ok);
    } catch (_error) {
      return false;
    }
  }

  async function uploadFile(file, options = {}) {
    const fetchFn = options.fetch || globalThis.fetch;
    if (!file || !(Number(file.size) > 0)) {
      throw new Error(t('Choose a non-empty file to upload.'));
    }
    if (typeof fetchFn !== 'function') {
      throw new Error(t('Uploads require a local server connection.'));
    }
    const filename = String(options.filename || file.name || 'upload.bin');
    const contentType = String(options.contentType || file.type || 'application/octet-stream');
    const purpose = String(options.purpose || 'import_source');
    const worldId = options.worldId || null;
    const signal = options.signal || null;
    const onProgress = typeof options.onProgress === 'function' ? options.onProgress : null;
    const maxRetries = Number.isInteger(options.maxRetries) ? Math.max(0, options.maxRetries) : MAX_RETRIES;
    const totalBytes = Number(file.size);

    const openResponse = await fetchFn('/api/uploads', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        filename,
        size: totalBytes,
        content_type: contentType,
        purpose,
        ...(worldId ? { world_id: worldId } : {}),
      }),
      ...(signal ? { signal } : {}),
    });
    const opened = await parseJsonSafe(openResponse);
    if (!openResponse.ok || !opened?.upload_id) {
      const err = new Error(said(opened, t('Could not start uploading {name}.', { name: filename })));
      err.status = openResponse.status;
      err.reason = opened?.reason || 'open_failed';
      throw err;
    }

    const uploadId = String(opened.upload_id);
    const chunkBytes = Math.max(
      64 * 1024,
      Math.min(16 * 1024 * 1024, Number(options.chunkBytes || opened.chunk_bytes || DEFAULT_CHUNK_BYTES)),
    );
    const hasher = createSha256();
    let hashedUntil = 0;
    let offset = Number(opened.offset || 0);

    const emit = (phase, loaded) => {
      if (!onProgress) return;
      const percent = totalBytes > 0 ? Math.min(100, Math.round((loaded / totalBytes) * 100)) : 100;
      onProgress({
        uploadId,
        filename,
        phase,
        uploadedBytes: loaded,
        totalBytes,
        percent,
        text: progressText(filename, loaded, totalBytes, phase),
      });
    };

    emit('uploading', 0);

    try {
      while (offset < totalBytes) {
        if (signal?.aborted) {
          await cancelUpload(uploadId, fetchFn);
          const aborted = new Error(t('Upload of {name} was cancelled.', { name: filename }));
          aborted.name = 'AbortError';
          throw aborted;
        }
        const end = Math.min(offset + chunkBytes, totalBytes);
        const slice = file.slice(offset, end);
        const buffer = await readSliceBuffer(slice);
        const bytes = new Uint8Array(buffer);
        if (offset === hashedUntil) {
          hasher.update(bytes);
          hashedUntil = end;
        } else if (end > hashedUntil) {
          hasher.update(bytes.subarray(hashedUntil - offset));
          hashedUntil = end;
        }

        let attempt = 0;
        let sent = false;
        while (!sent) {
          try {
            const chunkResponse = await fetchFn(`/api/uploads/${encodeURIComponent(uploadId)}/chunk`, {
              method: 'POST',
              headers: {
                'Content-Type': 'application/octet-stream',
                'X-Upload-Offset': String(offset),
              },
              body: bytes,
              ...(signal ? { signal } : {}),
            });
            const chunkData = await parseJsonSafe(chunkResponse);
            if (chunkResponse.ok) {
              offset = Number(chunkData?.offset ?? end);
              sent = true;
              emit('uploading', offset);
              break;
            }
            if (chunkResponse.status === 409 && Number.isFinite(Number(chunkData?.expected_offset))) {
              const serverOffset = Number(chunkData.expected_offset);
              if (serverOffset !== offset && attempt < maxRetries) {
                offset = serverOffset;
                sent = true;
                break;
              }
            }
            const err = new Error(said(chunkData, t('Upload of {name} failed.', { name: filename })));
            err.status = chunkResponse.status;
            err.reason = chunkData?.reason || 'chunk_failed';
            throw err;
          } catch (error) {
            if (error?.name === 'AbortError' || signal?.aborted) {
              await cancelUpload(uploadId, fetchFn);
              const aborted = new Error(t('Upload of {name} was cancelled.', { name: filename }));
              aborted.name = 'AbortError';
              throw aborted;
            }
            if (error?.status && ((error.status >= 400 && error.status < 500 && error.status !== 409) || error.status === 507)) {
              throw error;
            }
            attempt += 1;
            if (attempt > maxRetries) throw error;
            // A dropped connection or a chunk the server is still finishing:
            // give it a moment before asking where to resume.
            await pause(Math.min(4000, 400 * attempt));
            // Query authoritative server offset before resuming after a dropped chunk.
            try {
              const statusResp = await fetchFn(`/api/uploads/${encodeURIComponent(uploadId)}`);
              const statusData = await parseJsonSafe(statusResp);
              if (statusResp.ok && Number.isFinite(Number(statusData?.offset))) {
                const serverOffset = Number(statusData.offset);
                if (serverOffset !== offset) {
                  offset = serverOffset;
                  sent = true;
                  break;
                }
              }
            } catch (_ignore) {
              // Retry same offset if status probe also failed transiently.
            }
          }
        }
      }

      emit('verifying', totalBytes);
      const commitResponse = await fetchFn(`/api/uploads/${encodeURIComponent(uploadId)}/commit`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ size: totalBytes, sha256: hasher.hex() }),
        ...(signal ? { signal } : {}),
      });
      const committed = await parseJsonSafe(commitResponse);
      if (!commitResponse.ok || !committed?.upload_id) {
        const err = new Error(said(committed, t('Could not verify {name}.', { name: filename })));
        err.status = commitResponse.status;
        err.reason = committed?.reason || 'commit_failed';
        throw err;
      }
      emit('done', totalBytes);
      return committed;
    } catch (error) {
      if (error?.name !== 'AbortError') {
        await cancelUpload(uploadId, fetchFn);
      }
      throw error;
    }
  }

  return {
    DEFAULT_CHUNK_BYTES,
    createSha256,
    formatMegabytes,
    progressText,
    uploadFile,
    cancelUpload,
  };
});
