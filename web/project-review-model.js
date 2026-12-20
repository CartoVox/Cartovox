/* Read-only projections of owner reports. A missing check is never a pass. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasProjectReviewModel = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const array = (value, label) => {
    if (!Array.isArray(value)) throw new Error(t('{label} is unavailable in this saved world.', { label }));
    return value;
  };
  function atlas(data) {
    const reports = data.atlas_freshness_by_lettering;
    if (!reports?.named || !reports?.unlabelled) throw new Error(t('Sheet freshness could not be read.'));
    const items = [];
    let examined = 0;
    for (const variant of ['named', 'unlabelled']) {
      for (const plate of array(reports[variant].plates, t('Sheet freshness'))) {
        examined += 1;
        if (plate.status === 'current') continue;
        const label = {older: 'Needs refresh', unknown: 'Unverified', not_drawn: 'Optional sheet'}[plate.status] || 'Unverified';
        const lettering = variant === 'named' ? t('Labelled') : t('No labels');
        const title = t('{title} · {name}', {title: plate.title || plate.file, name: lettering});
        items.push({source: 'atlas', title, label: t(label), optional: plate.status === 'not_drawn',
          detail: t(plate.reason || 'Open the sheet to review its saved inputs.'),
          action: plate.status === 'not_drawn' ? 'Drawing options' : 'Review sheet',
          target: {file: plate.file, variant, missing: plate.status === 'not_drawn'}});
      }
    }
    return {items, note: t('Sheet variants checked: {count}. City plans are excluded.', {count: examined})};
  }
  function nameKind(type) {
    const label = {cities: 'Cities & towns', waters: 'Seas & straits', ranges: 'Mountain ranges',
      powers: 'Places of power', peaks: 'Summits'}[type];
    return type && t(label || type[0].toUpperCase() + type.slice(1));
  }
  function naming(data) {
    const records = array(data.registry?.records, t('Name registry')), items = [], seen = new Set();
    const chosen = new Set(records.filter(row => row.status === 'locked' || row.status === 'accepted').map(row => row.id));
    for (const record of records) {
      for (const conflict of record.conflicts || []) {
        const pair = [record.id, conflict.with || conflict.name].sort().join('\u0000');
        if (seen.has(pair)) continue;
        seen.add(pair);
        items.push({source: 'naming', title: `${record.canonical} / ${conflict.name}`,
          optional: !chosen.has(record.id) && !chosen.has(conflict.with),
          label: conflict.severity === 'high' ? 'High similarity' : 'Similar names',
          detail: [nameKind(record.type), record.scope === 'major' ? t('Major name') : record.scope === 'local' && t('Local name'),
            record.status === 'locked' && t('This name is author-locked.'),
            t('Could a reader confuse these names?')].filter(Boolean).join(' · '),
          conflictWith: conflict.with || conflict.name,
          action: 'Review name', target: {id: record.id}});
      }
      if (record.review_warnings?.length) items.push({source: 'naming', title: record.canonical,
        blocker: true, label: 'Author decision', detail: record.review_warnings.map(row => row.message || t('Famous-name match requires review.')).join(' '),
        action: 'Keep or rename', target: {id: record.id}});
    }
    return {items, note: t('Names checked: {count}. You decide whether they are too similar.', {count: records.length})};
  }
  function questions(world) {
    const rows = array(world.lore?.author_questions, t('Author questions'));
    const notes = {...world.lore?.author_notes, ...world.lore_overrides?.notes};
    const unanswered = rows.filter(row => {
      let text = String(notes[row.override_target?.note_slug || row.id] || '').trim();
      const heading = `## ${row.question || 'Author decision'}`;
      if (text.startsWith(heading)) text = text.slice(heading.length).trim();
      return !text;
    });
    return {items: unanswered.map(row => ({source: 'questions', optional: true, title: row.question,
      label: row.realm_name || 'Open question', detail: row.why_now || t('No answer saved yet.'),
      action: 'Write answer', target: {id: row.id}})),
    note: t('{answered} answered · {open} without a saved answer.', {answered: rows.length - unanswered.length, open: unanswered.length})};
  }
  function continuity(report) {
    const chapters = array(report.chapters, t('Continuity chapters')), items = [];
    const base = {source: 'continuity', action: 'Open checks'};
    const target = chapter => ({book: report.book, chapter: chapter?.file});
    const incomplete = !report.coverage || report.coverage.complete !== true;
    if (report.fresh === false || incomplete) items.push({...base,
      title: report.title || report.book, label: report.fresh === false ? 'Out of date' : 'Incomplete checks',
      detail: report.fresh === false ? t('Saved inputs changed while this report ran. Run checks again.')
        : (report.coverage?.checks || []).filter(row => ['failed', 'unavailable'].includes(row.status))
          .map(row => `${row.label}: ${row.reason || row.status}`).join(' · ') || t('Check coverage was not fully reported.'),
      target: target(chapters[0])});
    for (const chapter of chapters) {
      const context = `${report.title || report.book} · ${chapter.title || chapter.file}`;
      for (const issue of chapter.scene_issues || []) items.push({...base, title: issue.label || chapter.title,
        label: issue.confidence === 'low' ? 'Low confidence' : issue.kind_label || 'Continuity',
        detail: `${context} — ${issue.message || ''}`,
        target: {...target(chapter), finding: issue.id, scene: issue.scene_index}});
      for (const link of chapter.unresolved_links || []) items.push({...base, title: link.target,
        blocker: true, label: link.kind === 'figure' ? 'Missing map' : 'Unresolved link', detail: context,
        target: {...target(chapter), reference: link.target}});
    }
    return {items, partial: incomplete || report.fresh === false,
      note: [report.title || report.book, incomplete ? t('Incomplete checks') : t('Checked'),
        report.fresh === false && t('Out of date')].filter(Boolean).join(' · ')};
  }
  function plausibility(data) {
    const checks = array(data.checks, t('Plausibility checks'));
    const items = [];
    for (const check of checks) {
      const status = check.status;
      if (!['error', 'warning', 'note'].includes(status) && check.severity !== 'question') continue;
      const optional = !['error', 'warning'].includes(status);
      items.push({
        source: 'plausibility',
        title: check.title || check.id,
        label: status === 'error' ? t('Needs attention')
          : status === 'warning' ? t('Plausibility warning')
            : t('Question to inspect'),
        optional,
        blocker: status === 'error',
        detail: check.summary || check.message || check.note || t('Open the world map to inspect this climate finding.'),
        action: t('Review finding'),
        target: {id: check.id},
      });
    }
    const flagged = items.filter(row => !row.optional).length;
    return {items, note: t('Climate checks: {count} · Flagged: {flagged}', {count: checks.length, flagged})};
  }
  return {atlas, naming, questions, continuity, plausibility};
}));
