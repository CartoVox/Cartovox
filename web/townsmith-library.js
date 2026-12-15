/* SPDX-License-Identifier: MIT
 * Library door: a Town & Terrain file opens in the City Builder.
 * The file is their data; the town is planned with our engine.
 */
(function () {
  'use strict';
  var button = document.getElementById('btn-open-townsmith');
  var input = document.getElementById('townsmith-library-file');
  if (!button || !input) return;
  button.addEventListener('click', function () { input.click(); });
  input.addEventListener('change', function () {
    var file = input.files && input.files[0];
    input.value = '';
    if (!file) return;
    var reader = new FileReader();
    reader.onload = function () {
      try {
        sessionStorage.setItem('cartovox.townsmith.v1', JSON.stringify({
          name: String(file.name || '').replace(/\.json$/i, ''),
          text: String(reader.result || ''),
        }));
        location.assign('/city-builder.html?townsmith=1');
      } catch (error) { /* a file the page cannot hold stays on this door */ }
    };
    reader.readAsText(file);
  });
}());
