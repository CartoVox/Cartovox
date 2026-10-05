/* Application formatting composition and UI entry points. Dependencies are per app. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasAppFormatting = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';
    function create(environment) {
      const { Formatting, actions, elements, services, state } = environment;

      function num(v, suffix = '') {
        return Formatting.value(v, suffix);
      }

      function rounded(v, digits = 1, suffix = '') {
        return Formatting.rounded(v, digits, suffix);
      }

      function displayUnit(kind, value, digits = null, options = {}) {
        const settings = digits == null ? options : { ...options, digits };
        return window.AtlasUnits?.format(kind, value, settings) || '—';
      }

      function displayUnitNumber(kind, value, digits = null, options = {}) {
        const settings = digits == null ? options : { ...options, digits };
        return window.AtlasUnits?.number(kind, value, settings) || '—';
      }

      function displayUnitRange(kind, values, digits = null, options = {}) {
        const settings = digits == null ? options : { ...options, digits };
        return window.AtlasUnits?.range(kind, values, settings) || '—';
      }

      function displayMetricUnit(value, metricUnit, digits = 2, options = {}) {
        let kind = window.AtlasUnits?.kindForMetricUnit(metricUnit);
        if (options.delta && kind === 'temperature-c') kind = 'temperature-delta-c';
        if (kind) return displayUnit(kind, value, digits, options);
        const amount = Number(value);
        if (!Number.isFinite(amount)) return '—';
        const shown = amount.toLocaleString(undefined, {
          maximumFractionDigits: digits,
        });
        return `${options.sign && amount > 0 ? '+' : ''}${shown}${
          metricUnit ? ` ${metricUnit}` : ''}`;
      }

      function refreshDisplayUnits() {
        if (state.candidateWorlds.length) {
          actions.renderSeedGrid(state.candidateWorlds);
          actions.renderCompareGrid();
        }
        if (state.savedWorlds.length) actions.renderArchiveGrid(state.savedWorlds);
        if (state.activeWorldData) {
          actions.renderStatsStrip(state.activeWorldData.stats
            || state.activeWorldData.summary?.planet || {});
        }
        actions.updateMapMeasurementUI();
        actions.syncMapMeasurementOverlay();
        actions.updateMapResolutionBadge();
        actions.renderMapLayerLegend(actions.currentMapView());
        if (state.reportPlace && !elements.cellInspector?.classList.contains('hidden')) {
          actions.inspectMapCell(state.reportPlace.latitude, state.reportPlace.longitude);
        }
        actions.renderRegionCatalog();
        if (state.activeRegion) actions.renderRegionalBrief(state.activeRegion);
        if (state.activeCodexView === 'lands') actions.renderLandsView();
        if (state.activeGeologicHistory) {
          actions.renderGeologicSnapshot(state.activeGeologicSnapshot);
        }
        if (state.travelResult) actions.renderTravelRoute(state.travelResult);
        if (state.campaignData) actions.renderCampaignLinks(actions.activeCampaign());
        if (services.climateLabDomain.hasFrames()) actions.renderClimateLabSeason();
        if (services.erosionLabDomain.hasPreview()) actions.renderErosionPreview();
      }

      function figure(label, value) {
        return `<div class="figure">
            <span class="figure-label">${actions.escapeHtml(label)}</span>
            <span class="figure-value">${actions.escapeHtml(value)}</span>
          </div>`;
      }

      function contractBadgeText(contract) {
        return services.candidateResultsDomain.contractBadge(contract);
      }

      return {
        num,
        rounded,
        displayUnit,
        displayUnitNumber,
        displayUnitRange,
        displayMetricUnit,
        refreshDisplayUnits,
        figure,
        contractBadgeText,
      };
    }
    return { create };
}));
