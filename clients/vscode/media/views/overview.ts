// Terminal and read-only views of the pinned companion at 4ef4925 (media/views/page.js and overview.js).
((HT) => {
  'use strict';

  const C = () => HT.copy.page;
  const el = (...args: any[]) => HT.el(...args);
  const items = (value: any): any[] => Array.isArray(value) ? value : [];
  const text = (value: any): string => typeof value === 'string' || typeof value === 'number' ? String(value) : '';

  function cell(ctx: any, figure: any) {
    if (!figure?.record_id || !figure.path) return '—';
    return ctx.components.cited(figure.text, { resultId: figure.record_id, path: figure.path, value: figure.value });
  }

  function criterionCell(ctx: any, criterion: any) {
    if (!criterion) return '—';
    const status = text(criterion.status).replaceAll('_', ' ');
    const bound = criterion.bound;
    if (!bound?.record_id || !bound.path || !Number.isFinite(bound.reference)) return status;
    const source = ctx.components.cited(ctx.format.number(bound.reference, 'f2'), {
      resultId: bound.record_id, path: bound.path, value: bound.reference,
    });
    return [status, ` · ${bound.text} (`, source, ' less ', ctx.format.number(bound.minimum * 100, 'f2'), '%)'];
  }

  function block(ctx: any) {
    const c = C();
    const claim = ctx.snapshot.claims;
    const revision = ctx.snapshot.criterion_revision;
    const conclusion = claim?.conclusion;
    const status = conclusion?.status ?? revision?.status;
    const comparison = items(claim?.configurations).map((model) =>
      el('tr', { 'data-configuration': model.configuration, 'data-chosen-configuration': model.chosen || null }, [
        el('th', { scope: 'row' }, [model.configuration, model.chosen ? ' · Chosen' : null]),
        el('td', {}, [cell(ctx, model.development)]), el('td', {}, [cell(ctx, model.final)]),
      ]));
    if (claim?.difference) {
      comparison.push(el('tr', {}, [
        el('th', { scope: 'row', text: 'Paired difference' }),
        el('td', {}, [cell(ctx, claim.difference.development)]), el('td', {}, [cell(ctx, claim.difference.final)]),
      ]));
    }
    const after = ctx.snapshot.after;
    return el('section', { className: 'ht-now', 'data-block': 'now', 'data-anchor': 'now', 'data-now': 'done' }, [
      el('h2', { text: c.claim }),
      conclusion?.text ? el('p', { 'data-conclusion-words': true, text: conclusion.text }) : null,
      status ? el('p', { 'data-claim-status': true, text: status }) : null,
      comparison.length || revision || claim?.criterion ? el('table', {}, [
        claim?.metric ? el('caption', { text: claim.unit ? `${claim.metric.toUpperCase()} (${claim.unit})` : claim.metric.toUpperCase() }) : null,
        el('thead', {}, [el('tr', {}, ['Configuration', c.devColumn, c.finalColumn].map((heading) => el('th', { scope: 'col', text: heading })))]),
        el('tbody', {}, [
          ...comparison,
          claim?.criterion ? el('tr', { 'data-claim-criterion': true }, [
            el('th', { scope: 'row', text: 'Success criterion' }),
            el('td', {}, [criterionCell(ctx, claim.criterion.development)]),
            el('td', {}, [criterionCell(ctx, claim.criterion.final)]),
          ]) : null,
          revision ? el('tr', {}, [el('td', { colspan: 3, text: revision.note })]) : null,
          revision?.criterion ? el('tr', {}, [el('td', { colspan: 3, text: revision.criterion })]) : null,
        ]),
      ]) : null,
      after?.text ? el('section', { 'data-after': true }, [el('h3', { text: c.after }), el('p', { text: after.text })]) : null,
    ]);
  }

  function deliverables(ctx: any) {
    const c = C();
    const current = items(ctx.snapshot.deliverables);
    if (!current.length) return el('p', { text: ctx.snapshot.deliverables_empty ?? c.notGeneratedYet });
    return el('ul', {}, current.map((receipt: any) => el('li', { 'data-deliverable': receipt.name }, [
      ...items(receipt.files).map((file) => el('p', { text: file.name, title: file.sha256 })),
      el('p', { text: receipt.status === 'current' ? 'up to date'
        : `out of date since write ${ctx.format.number(receipt.completed_sequence + 1, 'int')}` }),
      el('p', { text: c.askInChat }),
    ])));
  }

  function data(ctx: any) {
    const loaded = ctx.data('data');
    if (!ctx.fresh(loaded)) {
      ctx.want('data');
      return el('p', { className: 'muted', text: ctx.error('data')?.message ?? C().reading });
    }
    const view = loaded.model;
    const columns = items(view.columns).filter((column) => typeof column.name === 'string');
    const declared = new Set(columns.map((column) => column.name));
    const preview = items(view.sample?.columns).filter((column) => declared.has(column));
    const sample = typeof view.sample?.result_id === 'string' && preview.length
      ? items(view.sample.items).slice(0, 8) : [];
    return [
      el('table', { 'data-column-dictionary': true }, [
        el('tbody', {}, columns.map((column) => el('tr', {}, [
          el('th', { scope: 'row', text: column.name }),
          ...[column.type, column.role, column.unit].map((value) => el('td', { text: text(value) })),
        ]))),
      ]),
      sample.length ? el('table', { 'data-development-preview': true }, [
        el('thead', {}, [el('tr', {}, preview.map((name) => el('th', { scope: 'col', text: name })))]),
        el('tbody', {}, sample.map((row) => el('tr', {}, preview.map((name) => el('td', { text: text(row.values?.[name]) }))))),
      ]) : null,
    ];
  }

  HT.parts = HT.parts || {};
  HT.parts.done = { block };
  HT.parts.drawers = { data, deliverables };
})(Hypotrail);
