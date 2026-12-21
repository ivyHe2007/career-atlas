// Cloudflare Pages Advanced Mode Worker (_worker.js)
// Supported by both Dashboard Drag-and-Drop Direct Upload and Wrangler CLI.

function jsonResp(obj, status = 200) {
  return new Response(JSON.stringify(obj), {
    status,
    headers: {
      'Content-Type': 'application/json; charset=utf-8',
      'Access-Control-Allow-Origin': '*',
      'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
      'Access-Control-Allow-Headers': 'Content-Type'
    }
  });
}

async function handleChat(request, env) {
  const apiKey = (env.LLM_API_KEY || '').trim();
  let baseUrl = (env.LLM_BASE_URL || 'https://api.deepseek.com/v1/chat/completions').trim();
  const defaultModel = (env.LLM_MODEL || 'deepseek-chat').trim();

  // Defensively unwrap accidental Markdown link paste like [https://...](https://...)
  const mdMatch = baseUrl.match(/^\[([^\]]+)\]\(([^)]+)\)$/);
  if (mdMatch) baseUrl = mdMatch[2].trim();

  if (!apiKey) {
    return jsonResp(
      { error: '服务端尚未配置 LLM_API_KEY 环境变量，请在 Cloudflare Pages 后台 设置 -> 变量和密钥 中添加并重新部署。' },
      500
    );
  }

  try {
    const { messages = [], systemPrompt = '', jsonMode = false } = await request.json();
    const isGemini = baseUrl.includes('generativelanguage.googleapis.com');
    const candidates = isGemini
      ? Array.from(new Set([defaultModel, 'gemini-3.5-flash-lite', 'gemini-3.8-flash', 'gemini-flash-latest']))
      : [defaultModel];

    let lastStatus = 500;
    let lastError = '上游模型调用失败';

    for (const modelId of candidates) {
      const payload = {
        model: modelId,
        messages: systemPrompt ? [{ role: 'system', content: systemPrompt }, ...messages] : messages
      };
      if (!isGemini) payload.temperature = jsonMode ? 0.3 : 0.7;
      if (jsonMode) payload.response_format = { type: 'json_object' };

      const upstream = await fetch(baseUrl, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Authorization': 'Bearer ' + apiKey
        },
        body: JSON.stringify(payload)
      });

      if (upstream.ok) {
        const data = await upstream.json();
        const content = data?.choices?.[0]?.message?.content;
        if (!content) return jsonResp({ error: '模型返回内容为空' }, 502);
        return jsonResp({ content: content.trim(), model: modelId }, 200);
      }

      lastStatus = upstream.status;
      lastError = (await upstream.text().catch(() => '')) || upstream.statusText;
      if (!(isGemini && upstream.status === 404)) break;
    }

    return jsonResp({ error: lastError.slice(0, 240) }, lastStatus);
  } catch (err) {
    return jsonResp({ error: err.message || '代理转发异常' }, 500);
  }
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);

    if (url.pathname === '/api/chat') {
      if (request.method === 'OPTIONS') {
        return new Response(null, {
          status: 204,
          headers: {
            'Access-Control-Allow-Origin': '*',
            'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
            'Access-Control-Allow-Headers': 'Content-Type'
          }
        });
      }
      if (request.method === 'GET') {
        return jsonResp({
          ok: true,
          configured: Boolean((env.LLM_API_KEY || '').trim()),
          model: (env.LLM_MODEL || 'deepseek-chat').trim()
        });
      }
      if (request.method === 'POST') {
        return handleChat(request, env);
      }
      return jsonResp({ error: 'Method not allowed' }, 405);
    }

    return env.ASSETS.fetch(request);
  }
};
