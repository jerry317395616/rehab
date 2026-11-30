import { describe, expect, it } from 'vitest';
import { compareAssessments } from './comparisons';
import type { Assessment } from './service';

const entry = (
  name: string,
  stage: string,
  time: string,
  extra: Partial<Assessment> = {},
): Assessment => ({
  name,
  stage,
  assessed_at: time,
  assessment_template: '功能量表',
  template_digest: 'v1',
  validity: 'Current',
  score_algorithm: 'sum',
  scale_min: 0,
  scale_max: 10,
  linked: true,
  total_score: 0,
  ...extra,
});
describe('疗程内初末评对照', () => {
  it('只将本疗程同版本、实际早于末评的最近初评配对，保留零分', () => {
    const initial = entry('B', 'Initial', '2026-11-02');
    const final = entry('F', 'Final', '2026-11-07', { total_score: 4 });
    const rows = [
      final,
      entry('also-at-end', 'Initial', '2026-11-07'),
      entry('superseded', 'Initial', '2026-11-06', { validity: 'Superseded' }),
      entry('wrong-range', 'Initial', '2026-11-06', { scale_max: 20 }),
      entry('wrong-algorithm', 'Initial', '2026-11-06', {
        score_algorithm: 'weighted',
      }),
      entry('void-final', 'Final', '2026-11-10', { validity: 'Voided' }),
      entry('other-episode', 'Initial', '2026-11-05', { linked: false }),
      entry('other-version', 'Initial', '2026-11-04', {
        template_digest: 'v2',
      }),
      entry('other-scale', 'Initial', '2026-11-03', {
        assessment_template: '其他量表',
      }),
      initial,
      entry('old', 'Initial', '2026-11-01'),
      entry('later', 'Initial', '2026-11-08'),
    ];
    expect(compareAssessments(rows)).toEqual([{ initial, final }]);
    expect(rows[0]).toBe(final);
  });
  it('没有量表版本、同一记录时间或未关联的末评不能形成对照', () => {
    expect(
      compareAssessments([
        entry('A', 'Initial', '2026-11-02'),
        entry('F', 'Final', '2026-11-02'),
        entry('F2', 'Final', '2026-11-03', { template_digest: undefined }),
        entry('F3', 'Final', '2026-11-03', { linked: false }),
      ]),
    ).toEqual([]);
  });
});
