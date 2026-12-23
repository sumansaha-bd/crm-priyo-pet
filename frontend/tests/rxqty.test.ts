import test from 'node:test'
import assert from 'node:assert/strict'
import { rxQty } from '../src/rxqty.ts'

const q = (dose: any, times_per_day: any, days: any, base: any) => rxQty({ dose, times_per_day, days }, base)?.quantity ?? null

test('works out the quantity', () => {
  for (const [dose, times, days, base, want] of [
    ['0.25 tablet', '1+0+1', 7, 'tablet', 4], ['0.3 ml', '1+0+1', 7, 'ml', 4.2], ['0.1 ml', '1+1+1', '3', 'ml', 0.9], ['1 tablet', '1+1+1', '5', 'tablet', 15],
    ['1/2 tab', '1+0+1', 5, 'tablet', 5], ['½ tablet', '2', 3, 'tablet', 3], ['1½ tablet', '1+0+1', 7, 'tablet', 21], ['1 1/2 tablet', '1', 2, 'tablet', 3], ['১ ট্যাবলেট', '১+০+১', '৭', 'tablet', 14], ['0.3333 tablet', '3', 10, 'tablet', 10],
  ] as any[]) assert.equal(q(dose, times, days, base), want, `${dose} ${times} ${days}`)
})

test('stays silent when unclear', () => {
  for (const [dose, times, days, base] of [
    ['5 mg', '1+0+1', 7, 'tablet'], ['1 ml', '1+0+1', 7, 'tablet'], ['1', '1+0+1', 7, 'tablet'], ['1-2 tablet', '1+0+1', 7, 'tablet'], ['1 tablet or 2', '1+0+1', 7, 'tablet'], ['0 tablet', '1+0+1', 7, 'tablet'],
    ['1 2 tablet', '1+0+1', 7, 'tablet'], ['1/0 tablet', '1+0+1', 7, 'tablet'], ['1 tablet', '2+0+2', 7, 'tablet'], ['1 tablet', '0+0+0', 7, 'tablet'], ['1 tablet', '8 hourly', 7, 'tablet'], ['1 tablet', '1+0+1', '', 'tablet'],
    ['1 tablet', '1+0+1', 1.5, 'tablet'], ['', '1+0+1', 7, 'tablet'], ['1 tablet', '1+0+1', 7, undefined],
  ] as any[]) assert.equal(q(dose, times, days, base), null, `${dose} ${times} ${days}`)
})
