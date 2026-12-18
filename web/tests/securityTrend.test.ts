import { expect, test } from 'bun:test';
import { trend } from '../src/features/security/trend';

test('skip missing values, gaps and data outside the selected period', () => {
  const result = trend(
    [
      [1, 70, 2, 1],
      [2000, 0, 4, 3],
      [2120, 16, 6, 2],
      [2900, 44, 8, 1],
      [3020, null, 1, 2],
    ],
    1,
    4000,
    1
  );
  expect(result?.path.match(/M/g)).toHaveLength(2);
  expect(result?.min).toBe(0);
  expect(result?.max).toBe(44);
  expect(result?.current).toBeNull();
  expect(trend([], 2, 4000, 1)).toBeNull();
});
