import type { SecuritySnapshot } from '@/services/api/insights';

type Point = NonNullable<SecuritySnapshot['resources']>['points'][number];

// Real elapsed time on the horizontal axis. Gaps in the host samples break the line.
export function trend(points: Point[], index: 1 | 2 | 3, end: number, hours: number) {
  const span = hours * 3600;
  const start = end - span;
  const rows = points.filter(([time]) => time >= start && time <= end);
  const values = rows.map((row) => row[index]).filter((n): n is number => n !== null);
  if (!values.length) return null;
  const min = Math.min(...values);
  const max = Math.max(...values);
  const ceiling = index === 2 ? Math.max(256, Math.ceil(max / 256) * 256) : 100;
  const segments: string[] = [];
  let previous = 0;
  for (const row of rows) {
    const value = row[index];
    if (value === null) {
      previous = 0;
      continue;
    }
    const x = ((row[0] - start) / span) * 600;
    const y = 77 - (value / ceiling) * 72;
    const point = `${x.toFixed(2)},${y.toFixed(2)}`;
    if (!previous || row[0] - previous > 190) segments.push(`M${point}L${point}`);
    else segments[segments.length - 1] += `L${point}`;
    previous = row[0];
  }
  return { path: segments.join(' '), min, max, current: rows[rows.length - 1][index] };
}
