/**
 * Optional public READ ONLY check (Node.js >=22.4, no dependencies).
 * The committed output is the on-chain channel funding, NOT an off-chain invoice.
 * No wallet access, local RPC, signature, funding request or payment.
 */
import assert from 'node:assert/strict';

const endpoint = 'wss://testnet.ckb.dev/ws';
const funding = '0x9770a589ec162430e8acddc2388215ed881ad3e1d7e771f265d46829294c6b1c';
const blockHash = '0xe5756d920579e57aa7f088dc6b0de92362dec74fe6e484bbb64f9a1aabb6307c';
const genesis = '0x10639e0895502b5688a6be8cf69460d76541bfa4821629d86d62ba0aae3f9606';
const height = 23385644;
const capacity = 70000000000n;
const methods = [
  ['get_block_hash', ['0x0']],
  ['get_block_hash', ['0x' + height.toString(16)]],
  ['get_transaction', [funding]],
];

if (typeof WebSocket !== 'function') {
  console.error('Use Node.js 22.4 or later with its built-in WebSocket.');
  process.exit(2);
}

async function query() {
  const ws = new WebSocket(endpoint);
  return new Promise((resolve, reject) => {
    const received = new Map();
    let finished = false;
    function finish(error) {
      if (finished) return;
      finished = true;
      clearTimeout(timer);
      if (ws.readyState < 2) ws.close();
      if (error) reject(error);
      else resolve(methods.map((_, i) => received.get(i)));
    }
    const timer = setTimeout(() => finish(new Error('public RPC timed out')), 20000);
    ws.onopen = () => methods.forEach(([method, params], id) => {
      ws.send(JSON.stringify({jsonrpc: '2.0', method, params, id}));
    });
    ws.onmessage = event => {
      try {
        const obj = JSON.parse(event.data);
        if (obj.jsonrpc !== '2.0' || !Number.isInteger(obj.id) ||
            obj.id < 0 || obj.id >= methods.length || received.has(obj.id) ||
            obj.error || !obj.result) throw new Error('missing or malformed RPC data');
        received.set(obj.id, obj.result);
        if (received.size === methods.length) finish();
      } catch (err) {
        finish(err);
      }
    };
    ws.onerror = () => finish(new Error('public RPC unavailable'));
    ws.onclose = () => finish(new Error('connection closed'));
  });
}

try {
  const [chain, canonicalBlock, info] = await query();
  assert.equal(chain, genesis, 'wrong network');
  assert.equal(canonicalBlock, blockHash, 'height does not match the captured block');
  assert.equal(info.tx_status?.status, 'committed', 'transaction not committed');
  assert.equal(info.tx_status.block_hash, blockHash, 'wrong commitment block');
  assert.equal(info.transaction?.hash, funding, 'wrong transaction');
  assert.equal(BigInt(info.transaction.outputs[0].capacity), capacity, 'wrong capacity');
  console.log('PASS: Pudge public testnet, block', height, 'committed, output 0 = 700 test CKB.');
  console.log('Channel funding tx:', funding);
  console.log('This does NOT prove an off-chain payment or current channel liquidity.');
} catch (err) {
  console.error('UNVERIFIED: public funding check did not pass.', err.message.split('\n')[0]);
  process.exitCode = 1;
}
