/**
 * Foundry Hosted Agent Responses protocol server — TypeScript equivalent of app_server.py
 *
 * There is no TypeScript equivalent of the Python `azure-ai-agentserver-responses`
 * package. The OpenAI TypeScript SDK (`openai` npm) provides CLIENT-side Responses
 * API types, not a server implementation.
 *
 * This file implements the same protocol manually with Express:
 *   POST /responses  ← { input, stream, store, previous_response_id? }
 *                    → OpenAI Responses API JSON format
 *
 * The ADK framework (Runner, InMemorySessionService, LlmAgent) is used
 * identically to the Python version for session management and agent execution.
 */

import 'dotenv/config';
import express from 'express';
import { randomUUID } from 'crypto';
import { Runner, InMemorySessionService } from '@google/adk';
import { rootAgent } from './greeting_agent/agent.js';

const app = express();
app.use(express.json());

const PORT = parseInt(process.env.PORT ?? '8088', 10);
const APP_NAME = 'greeting_agent';

// ── ADK runtime (mirrors Python app_server.py lazy-init pattern) ──────────

const sessionService = new InMemorySessionService();
const runner = new Runner({
  agent: rootAgent,
  appName: APP_NAME,
  sessionService,
});

// ── In-memory store: responseId → sessionId (for multi-turn threading) ────

const responseToSession = new Map<string, string>();
// Track sessions we have already created so we never call createSession
// twice on the same session (which resets ADK's in-memory history).
const createdSessions = new Set<string>();
// ── Responses protocol endpoint ───────────────────────────────────────────

interface ResponsesRequest {
  input: string;
  stream?: boolean;
  store?: boolean;
  previous_response_id?: string;
}

app.post('/responses', async (req, res) => {
  try {
    const { input, previous_response_id }: ResponsesRequest = req.body;

    // Resolve or mint a session ID (for multi-turn continuity)
    const sessionId =
      (previous_response_id && responseToSession.get(previous_response_id)) ??
      `session-${randomUUID()}`;

    // Ensure the session exists — only create it once; subsequent turns
    // must reuse the existing session so ADK keeps the conversation history.
    if (!createdSessions.has(sessionId)) {
      await sessionService.createSession({
        appName: APP_NAME,
        userId: sessionId,
        sessionId,
      });
      createdSessions.add(sessionId);
    }

    // Build the user message in @google/genai Content format
    const newMessage = {
      role: 'user' as const,
      parts: [{ text: input }],
    };

    // Run the agent via ADK Runner (same event loop as Python)
    let replyText = '';
    for await (const event of runner.runAsync({
      userId: sessionId,
      sessionId,
      newMessage,
    })) {
      if (event.content?.parts) {
        for (const part of event.content.parts) {
          if (typeof part === 'object' && 'text' in part && part.text) {
            replyText += part.text;
          }
        }
      }
    }

    // Mint a stable response ID and persist session mapping for next turn
    const responseId = `resp_${randomUUID().replace(/-/g, '').slice(0, 24)}`;
    responseToSession.set(responseId, sessionId);

    // Return in OpenAI Responses API format (same as Python version)
    res.json({
      id: responseId,
      object: 'response',
      created_at: Math.floor(Date.now() / 1000),
      status: 'completed',
      output: [
        {
          type: 'message',
          role: 'assistant',
          content: [{ type: 'output_text', text: replyText }],
        },
      ],
    });
  } catch (err) {
    console.error('[/responses] error:', err);
    res.status(500).json({ error: String(err) });
  }
});

app.listen(PORT, '0.0.0.0', () => {
  console.log(`ADK agent server listening on http://0.0.0.0:${PORT}/responses`);
  console.log(`Model: azure/${process.env.AZURE_DEPLOYMENT_NAME ?? 'gpt-4.1'}`);
});
