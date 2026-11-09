const fields = ['conclusion', 'recommendations', 'problem', 'goal', 'review_on', 'observed_at', 'notes'];
export function assessmentEntry(values = {}, base = {}, definition = { parameters: [] }) {
  const result = {};
  for (const field of fields) {
    const value = Object.hasOwn(values, field) ? values[field] : base[field];
    result[field] =
      value && typeof value.format === 'function'
        ? value.format(field === 'review_on' ? 'YYYY-MM-DD' : 'YYYY-MM-DD HH:mm:ss')
        : (value ?? '');
  }
  result.answers = definition.parameters.map((p, i) => {
    const row = { ...(base.answers?.[i] || {}), ...(values.answers?.[i] || {}) };
    const state = row.state || 'Unanswered';
    return {
      idx: p.idx,
      state,
      score: state === 'Answered' && row.score !== '' ? (row.score ?? null) : null,
      reason: row.reason || '',
    };
  });
  return result;
}
export function assessmentProgress(content, definition) {
  const values = content.answers || [];
  const scored = values.filter(
    (r) => r.state === 'Answered' && typeof r.score === 'number' && Number.isFinite(r.score),
  );
  return {
    answered: scored.length,
    total: definition.parameters.length,
    complete: scored.length === definition.parameters.length && definition.parameters.length > 0,
    percent: definition.parameters.length
      ? Math.round((scored.length / definition.parameters.length) * 100)
      : 0,
  };
}
