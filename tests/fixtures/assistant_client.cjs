// Reusable local driver for the unmodified MCP SDK. Commands/results use one JSON object per line.
const { Client } = require('@modelcontextprotocol/sdk/client/index.js');
const { StreamableHTTPClientTransport } = require('@modelcontextprotocol/sdk/client/streamableHttp.js');
const readline = require('node:readline');
let client, transport;
async function execute(request) {
  switch (request.op) {
    case 'connect': {
      const url = new URL(request.url);
      if (url.protocol !== 'http:' || url.hostname !== '127.0.0.1' || url.pathname !== '/mcp') throw Error('loopback only');
      transport = new StreamableHTTPClientTransport(url, {
        requestInit: { headers: { Authorization: request.authorization } },
        fetch: (target, options) => {
          if (new URL(target).origin !== url.origin) throw Error('unexpected destination');
          return fetch(target, { ...options, redirect: 'error' });
        }
      });
      client = new Client({name: 'local-test-client', version: '1'});
      await client.connect(transport);
      return client.getServerVersion();
    }
    case 'list': return (await client.listTools()).tools.map(tool => tool.name);
    case 'call': {
      const result = await client.callTool({name: request.name, arguments: request.args || {}});
      if (result.isError) throw Error('tool error');
      return JSON.parse(result.content[0].text);
    }
    case 'end': await transport.terminateSession(); return true;
    default: throw Error('unknown driver command');
  }
}
(async () => {
  const lines = readline.createInterface({input: process.stdin});
  for await (const line of lines) {
    try { console.log(JSON.stringify({value: await execute(JSON.parse(line))})); }
    catch (error) { console.log(JSON.stringify({failed: true, code: error.code || null})); }
  }
  if (client) await client.close();
})().catch(() => process.exitCode = 1);
