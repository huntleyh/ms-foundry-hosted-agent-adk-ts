/**
 * Custom ADK model class that routes LlmRequest → Azure OpenAI.
 *
 * LiteLLM is Python-only in ADK, so for TypeScript we subclass BaseLlm
 * directly and bridge to the `openai` npm package's AzureOpenAI client.
 *
 * Auth priority (same as Python agent.py):
 *   1. AZURE_API_KEY env var → passed as api_key header
 *   2. DefaultAzureCredential → Entra token (managed identity / az login)
 */

import 'dotenv/config';
import { BaseLlm } from '@google/adk';
import type { LlmRequest } from '@google/adk';
import type { LlmResponse } from '@google/adk';
import type { BaseLlmConnection } from '@google/adk';
import { AzureOpenAI } from 'openai';
import {
  DefaultAzureCredential,
  getBearerTokenProvider,
} from '@azure/identity';

// ── Build the Azure OpenAI client (called once at module load) ─────────────

function buildClient(): AzureOpenAI {
  const endpoint = process.env.AZURE_API_BASE ?? '';
  const apiVersion =
    process.env.AZURE_API_VERSION ?? '2024-12-01-preview';
  const deployment = process.env.AZURE_DEPLOYMENT_NAME ?? 'gpt-4.1';
  const apiKey = process.env.AZURE_API_KEY;

  if (apiKey) {
    console.log('[AzureOpenAIModel] Using API key authentication');
    return new AzureOpenAI({ endpoint, apiKey, apiVersion, deployment });
  }

  console.log('[AzureOpenAIModel] Using DefaultAzureCredential (Entra ID)');
  const azureADTokenProvider = getBearerTokenProvider(
    new DefaultAzureCredential(),
    'https://cognitiveservices.azure.com/.default',
  );
  return new AzureOpenAI({
    endpoint,
    azureADTokenProvider,
    apiVersion,
    deployment,
  });
}

const _client = buildClient();

// ── Helper: convert @google/genai Content[] → OpenAI messages ─────────────

type OAIRole = 'system' | 'user' | 'assistant';

function contentToMessages(
  llmRequest: LlmRequest,
): Array<{ role: OAIRole; content: string }> {
  const messages: Array<{ role: OAIRole; content: string }> = [];

  // System instruction lives in config
  const sysInstruction = llmRequest.config?.systemInstruction;
  if (sysInstruction && typeof sysInstruction === 'string') {
    messages.push({ role: 'system', content: sysInstruction });
  }

  // Conversation history
  for (const content of llmRequest.contents ?? []) {
    const text = (content.parts ?? [])
      .map((p) => (typeof p === 'object' && 'text' in p ? p.text : ''))
      .filter(Boolean)
      .join('');

    // ADK uses 'user' and 'model'; OpenAI uses 'user' and 'assistant'
    const role: OAIRole =
      content.role === 'model' ? 'assistant' : 'user';

    if (text) messages.push({ role, content: text });
  }

  return messages;
}

// ── AzureOpenAIModel ───────────────────────────────────────────────────────

export class AzureOpenAIModel extends BaseLlm {
  static override readonly supportedModels = [/^azure\/.+/];

  constructor() {
    super({ model: `azure/${process.env.AZURE_DEPLOYMENT_NAME ?? 'gpt-4.1'}` });
  }

  async *generateContentAsync(
    llmRequest: LlmRequest,
    _stream?: boolean,
    _abortSignal?: AbortSignal,
  ): AsyncGenerator<LlmResponse, void> {
    const messages = contentToMessages(llmRequest);
    const deployment = process.env.AZURE_DEPLOYMENT_NAME ?? 'gpt-4.1';

    const completion = await _client.chat.completions.create({
      model: deployment,
      messages,
    });

    const text = completion.choices[0]?.message?.content ?? '';

    // Return in @google/genai Content format that ADK expects
    yield {
      content: {
        role: 'model',
        parts: [{ text }],
      },
    };
  }

  connect(_llmRequest: LlmRequest): Promise<BaseLlmConnection> {
    return Promise.reject(
      new Error('Live streaming connections are not supported by AzureOpenAIModel'),
    );
  }
}
