import type { Assessment } from './service';

/** Keep each final assessment paired only with an earlier, comparable baseline. */
export function compareAssessments(rows: Assessment[]) {
  const baseline = new Map<string, Assessment>();
  const comparisons: { initial: Assessment; final: Assessment }[] = [];
  const eligible = rows.filter(
    (r) =>
      r.linked &&
      r.validity === 'Current' &&
      r.assessed_at &&
      r.assessment_template &&
      r.template_digest &&
      r.score_algorithm &&
      r.scale_min != null &&
      r.scale_max != null,
  );
  for (const item of eligible.sort(
    (a, b) =>
      String(a.assessed_at).localeCompare(String(b.assessed_at)) ||
      Number(a.stage === 'Initial') - Number(b.stage === 'Initial') ||
      a.name.localeCompare(b.name),
  )) {
    const key = JSON.stringify([
      item.assessment_template,
      item.template_digest,
      item.score_algorithm,
      item.scale_min,
      item.scale_max,
    ]);
    if (item.stage === 'Initial') baseline.set(key, item);
    if (item.stage === 'Final') {
      const initial = baseline.get(key);
      if (initial && String(initial.assessed_at) < String(item.assessed_at))
        comparisons.push({ initial, final: item });
    }
  }
  return comparisons;
}
