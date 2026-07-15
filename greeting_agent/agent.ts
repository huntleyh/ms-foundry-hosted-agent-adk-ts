/**
 * Greeting agent definition — TypeScript equivalent of greeting_agent/agent.py
 *
 * Uses @google/adk LlmAgent with a custom AzureOpenAIModel instead of
 * LiteLlm (which is Python-only in ADK). All ADK framework features
 * (sessions, events, multi-turn) work identically.
 */

import { LlmAgent } from '@google/adk';
import { AzureOpenAIModel } from './azure_openai_model.js';

export const rootAgent = new LlmAgent({
  name: 'greeting_agent',
  model: new AzureOpenAIModel(),
  instruction:
    'You are a helpful assistant. Greet the user warmly and answer their questions.',
});
