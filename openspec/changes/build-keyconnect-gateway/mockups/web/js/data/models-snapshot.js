// Snapshot of https://models.dev/api.json (real data, trimmed) used as mockup fixture.
export const MODELS_SNAPSHOT = [
{
"provider": "anthropic",
"id": "claude-fable-5-2",
"name": "Claude Fable 5.2",
"release": "2026-11-09",
"context": 1000000,
"output": 128000,
"cost": {
"input": 8,
"output": 40,
"cache_read": 0.2,
"cache_write": 10
},
"reasoning": true,
"efforts": [
"low",
"medium",
"high",
"xhigh",
"max"
],
"tools": true,
"input": [
"text",
"image",
"pdf"
]
},
{
"provider": "anthropic",
"id": "claude-haiku-5-5",
"name": "Claude Haiku 5.5",
"release": "2026-10-07",
"context": 1000000,
"output": 128000,
"cost": {
"input": 0.1,
"output": 0.5,
"cache_read": 0.01,
"cache_write": 0.125,
"tiers": [
{
"input": 0.5,
"output": 2.5,
"cache_read": 0.05,
"cache_write": 0.625,
"tier": {
"type": "context",
"size": 100000
}
}
]
},
"reasoning": true,
"efforts": [
"low",
"medium",
"high",
"xhigh",
"max"
],
"tools": true,
"input": [
"text",
"image",
"pdf"
]
},
{
"provider": "anthropic",
"id": "claude-sonnet-5-5",
"name": "Claude Sonnet 5.5",
"release": "2026-09-28",
"context": 1000000,
"output": 128000,
"cost": {
"input": 2,
"output": 10,
"cache_read": 0.1,
"cache_write": 2.5
},
"reasoning": true,
"efforts": [
"low",
"medium",
"high",
"xhigh",
"max"
],
"tools": true,
"input": [
"text",
"image",
"pdf"
]
},
{
"provider": "anthropic",
"id": "claude-opus-5-5",
"name": "Claude Opus 5.5",
"release": "2026-09-22",
"context": 1000000,
"output": 128000,
"cost": {
"input": 4,
"output": 20,
"cache_read": 0.2,
"cache_write": 5
},
"reasoning": true,
"efforts": [
"low",
"medium",
"high",
"xhigh",
"max"
],
"tools": true,
"input": [
"text",
"image",
"pdf"
]
},
{
"provider": "anthropic",
"id": "claude-fable-5-1",
"name": "Claude Fable 5.1",
"release": "2026-09-01",
"context": 1000000,
"output": 128000,
"cost": {
"input": 10,
"output": 50,
"cache_read": 0.25,
"cache_write": 12.5
},
"reasoning": true,
"efforts": [
"low",
"medium",
"high",
"xhigh",
"max"
],
"tools": true,
"input": [
"text",
"image",
"pdf"
]
},
{
"provider": "anthropic",
"id": "claude-opus-5",
"name": "Claude Opus 5",
"release": "2026-07-24",
"context": 1000000,
"output": 128000,
"cost": {
"input": 5,
"output": 25,
"cache_read": 0.5,
"cache_write": 6.25
},
"reasoning": true,
"efforts": [
"low",
"medium",
"high",
"xhigh",
"max"
],
"tools": true,
"input": [
"text",
"image",
"pdf"
]
},
{
"provider": "openai",
"id": "gpt-6.1-terra",
"name": "GPT-6.1 Terra",
"release": "2026-10-26",
"context": 1050000,
"output": 128000,
"cost": {
"input": 1,
"output": 5,
"cache_read": 0.05,
"cache_write": 1.25,
"tiers": [
{
"input": 2,
"output": 7.5,
"cache_read": 0.1,
"cache_write": 2.5,
"tier": {
"type": "context",
"size": 272000
}
}
],
"context_over_200k": {
"input": 2,
"output": 7.5,
"cache_read": 0.1,
"cache_write": 2.5
}
},
"reasoning": true,
"efforts": [
"none",
"low",
"medium",
"high",
"xhigh",
"max"
],
"tools": true,
"input": [
"text",
"image",
"pdf"
]
},
{
"provider": "openai",
"id": "gpt-6.1-sol",
"name": "GPT-6.1 Sol",
"release": "2026-09-29",
"context": 1050000,
"output": 128000,
"cost": {
"input": 2,
"output": 10,
"cache_read": 0.1,
"cache_write": 2.5,
"tiers": [
{
"input": 4,
"output": 15,
"cache_read": 0.2,
"cache_write": 5,
"tier": {
"type": "context",
"size": 272000
}
}
],
"context_over_200k": {
"input": 4,
"output": 15,
"cache_read": 0.2,
"cache_write": 5
}
},
"reasoning": true,
"efforts": [
"low",
"medium",
"high",
"xhigh",
"max"
],
"tools": true,
"input": [
"text",
"image",
"pdf"
]
},
{
"provider": "openai",
"id": "gpt-6-luna",
"name": "GPT-6 Luna",
"release": "2026-09-22",
"context": 1050000,
"output": 128000,
"cost": {
"input": 0.1,
"output": 0.5,
"cache_read": 0.01,
"cache_write": 0.125,
"tiers": [
{
"input": 0.2,
"output": 0.75,
"cache_read": 0.02,
"cache_write": 0.25,
"tier": {
"type": "context",
"size": 272000
}
}
],
"context_over_200k": {
"input": 0.2,
"output": 0.75,
"cache_read": 0.02,
"cache_write": 0.25
}
},
"reasoning": true,
"efforts": [
"none",
"low",
"medium",
"high",
"xhigh",
"max"
],
"tools": true,
"input": [
"text",
"image",
"pdf"
]
},
{
"provider": "openai",
"id": "gpt-6-sol",
"name": "GPT-6 Sol",
"release": "2026-09-22",
"context": 1050000,
"output": 128000,
"cost": {
"input": 2,
"output": 10,
"cache_read": 0.2,
"cache_write": 2.5,
"tiers": [
{
"input": 4,
"output": 15,
"cache_read": 0.4,
"cache_write": 5,
"tier": {
"type": "context",
"size": 272000
}
}
],
"context_over_200k": {
"input": 4,
"output": 15,
"cache_read": 0.4,
"cache_write": 5
}
},
"reasoning": true,
"efforts": [
"none",
"low",
"medium",
"high",
"xhigh",
"max"
],
"tools": true,
"input": [
"text",
"image",
"pdf"
]
},
{
"provider": "openai",
"id": "gpt-6-astra",
"name": "GPT-6 Astra",
"release": "2026-09-04",
"context": 1050000,
"output": 128000,
"cost": {
"input": 10,
"output": 50,
"cache_read": 1,
"cache_write": 12.5,
"tiers": [
{
"input": 20,
"output": 75,
"cache_read": 2,
"cache_write": 25,
"tier": {
"type": "context",
"size": 272000
}
}
],
"context_over_200k": {
"input": 20,
"output": 75,
"cache_read": 2,
"cache_write": 25
}
},
"reasoning": true,
"efforts": [
"low",
"medium",
"high",
"xhigh",
"max"
],
"tools": true,
"input": [
"text",
"image",
"pdf"
]
},
{
"provider": "openai",
"id": "gpt-daybreak-red-latest",
"name": "Daybreak Red",
"release": "2026-08-07",
"context": 400000,
"output": 128000,
"cost": {
"input": 12.5,
"output": 75,
"cache_read": 1.25,
"cache_write": 15.625
},
"reasoning": true,
"efforts": [
"none",
"low",
"medium",
"high",
"xhigh",
"max"
],
"tools": true,
"input": [
"text",
"image"
]
},
{
"provider": "google",
"id": "gemini-4-hydrogen",
"name": "Gemini 4 Hydrogen",
"release": "2026-11-12",
"context": 1048576,
"output": 65536,
"cost": {
"input": 1.5,
"output": 7.5,
"cache_read": 0.075,
"input_audio": 1.5
},
"reasoning": true,
"efforts": [
"low",
"medium",
"high",
"xhigh"
],
"tools": true,
"input": [
"text",
"image",
"video",
"audio",
"pdf"
]
},
{
"provider": "google",
"id": "gemini-4-carbon",
"name": "Gemini 4 Carbon",
"release": "2026-11-10",
"context": 1048576,
"output": 32768,
"cost": {
"input": 2,
"output": 10,
"cache_read": 0.1,
"input_audio": 2
},
"reasoning": true,
"efforts": [
"low",
"medium",
"high"
],
"tools": true,
"input": [
"text",
"image",
"video",
"audio",
"pdf"
]
},
{
"provider": "google",
"id": "gemini-4-argon",
"name": "Gemini 4 Argon",
"release": "2026-10-13",
"context": 1048576,
"output": 32768,
"cost": {
"input": 2,
"output": 10,
"cache_read": 0.1,
"input_audio": 2
},
"reasoning": true,
"efforts": [
"low",
"medium",
"high"
],
"tools": true,
"input": [
"text",
"image",
"video",
"audio",
"pdf"
]
},
{
"provider": "google",
"id": "gemini-3.8-flash",
"name": "Gemini 3.8 Flash",
"release": "2026-09-02",
"context": 1048576,
"output": 65536,
"cost": {
"input": 0.75,
"output": 3.75,
"cache_read": 0.075,
"input_audio": 0.75
},
"reasoning": true,
"efforts": [
"low",
"medium",
"high"
],
"tools": true,
"input": [
"text",
"image",
"video",
"audio",
"pdf"
]
},
{
"provider": "google",
"id": "gemini-3.7-flash",
"name": "Gemini 3.7 Flash",
"release": "2026-08-13",
"context": 1048576,
"output": 65536,
"cost": {
"input": 0.75,
"output": 3.75,
"cache_read": 0.075,
"input_audio": 0.75
},
"reasoning": true,
"efforts": [
"low",
"medium",
"high"
],
"tools": true,
"input": [
"text",
"image",
"video",
"audio",
"pdf"
]
},
{
"provider": "google",
"id": "gemini-flash-latest",
"name": "Gemini Flash Latest",
"release": "2026-08-13",
"context": 1048576,
"output": 65536,
"cost": {
"input": 0.75,
"output": 3.75,
"cache_read": 0.075,
"input_audio": 0.75
},
"reasoning": true,
"efforts": [
"low",
"medium",
"high"
],
"tools": true,
"input": [
"text",
"image",
"video",
"audio",
"pdf"
]
},
{
"provider": "github-copilot",
"id": "gemini-4-hydrogen",
"name": "Gemini 4 Hydrogen",
"release": "2026-11-12",
"context": 1048576,
"output": 65536,
"cost": {
"input": 1.5,
"output": 7.5,
"cache_read": 0.075
},
"reasoning": true,
"efforts": [
"low",
"medium",
"high",
"xhigh"
],
"tools": true,
"input": [
"text",
"image",
"pdf"
]
},
{
"provider": "github-copilot",
"id": "gemini-4-carbon",
"name": "Gemini 4 Carbon",
"release": "2026-11-10",
"context": 1048576,
"output": 65536,
"cost": {
"input": 2,
"output": 10,
"cache_read": 0.1
},
"reasoning": true,
"efforts": [
"low",
"medium",
"high"
],
"tools": true,
"input": [
"text",
"image",
"pdf"
]
},
{
"provider": "github-copilot",
"id": "claude-fable-5.2",
"name": "Claude Fable 5.2",
"release": "2026-11-09",
"context": 1000000,
"output": 128000,
"cost": {
"input": 8,
"output": 40,
"cache_read": 0.2,
"cache_write": 10
},
"reasoning": true,
"efforts": [
"low",
"medium",
"high",
"xhigh",
"max"
],
"tools": true,
"input": [
"text",
"image",
"pdf"
]
},
{
"provider": "github-copilot",
"id": "gpt-6.1-terra",
"name": "GPT-6.1 Terra",
"release": "2026-10-26",
"context": 1050000,
"output": 128000,
"cost": {
"input": 1,
"output": 5,
"cache_read": 0.05,
"cache_write": 1.25,
"tiers": [
{
"input": 2,
"output": 7.5,
"cache_read": 0.1,
"cache_write": 2.5,
"tier": {
"type": "context",
"size": 272000
}
}
],
"context_over_200k": {
"input": 2,
"output": 7.5,
"cache_read": 0.1,
"cache_write": 2.5
}
},
"reasoning": true,
"efforts": [
"none",
"low",
"medium",
"high",
"xhigh",
"max"
],
"tools": true,
"input": [
"text",
"image",
"pdf"
]
},
{
"provider": "github-copilot",
"id": "gemini-4-argon",
"name": "Gemini 4 Argon",
"release": "2026-10-13",
"context": 1048576,
"output": 65536,
"cost": {
"input": 2,
"output": 10,
"cache_read": 0.1
},
"reasoning": true,
"efforts": [
"low",
"medium",
"high"
],
"tools": true,
"input": [
"text",
"image",
"pdf"
]
},
{
"provider": "github-copilot",
"id": "claude-haiku-5.5",
"name": "Claude Haiku 5.5",
"release": "2026-10-07",
"context": 1000000,
"output": 128000,
"cost": {
"input": 0.1,
"output": 0.5,
"cache_read": 0.01,
"cache_write": 0.125,
"tiers": [
{
"input": 0.5,
"output": 2.5,
"cache_read": 0.05,
"cache_write": 0.625,
"tier": {
"type": "context",
"size": 100000
}
}
]
},
"reasoning": true,
"efforts": [
"low",
"medium",
"high",
"xhigh",
"max"
],
"tools": true,
"input": [
"text",
"image",
"pdf"
]
},
{
"provider": "moonshotai",
"id": "kimi-k3.1-pro",
"name": "Kimi K3.1 Pro",
"release": "2026-10-23",
"context": 1048576,
"output": 1048576,
"cost": {
"input": 2,
"output": 10,
"cache_read": 0.2,
"cache_write": 2
},
"reasoning": true,
"efforts": [
"low",
"high",
"max"
],
"tools": true,
"input": [
"text",
"image",
"video"
]
},
{
"provider": "moonshotai",
"id": "kimi-k3.1-pro-highspeed",
"name": "Kimi K3.1 Pro Highspeed",
"release": "2026-10-23",
"context": 1048576,
"output": 1048576,
"cost": {
"input": 4,
"output": 20,
"cache_read": 0.2,
"cache_write": 4
},
"reasoning": true,
"efforts": [
"low",
"high",
"max"
],
"tools": true,
"input": [
"text",
"image",
"video"
]
},
{
"provider": "moonshotai",
"id": "kimi-k3",
"name": "Kimi K3",
"release": "2026-07-16",
"context": 1048576,
"output": 1048576,
"cost": {
"input": 3,
"output": 15,
"cache_read": 0.3,
"cache_write": 3
},
"reasoning": true,
"efforts": [
"low",
"high",
"max"
],
"tools": true,
"input": [
"text",
"image",
"video"
]
},
{
"provider": "moonshotai",
"id": "kimi-k2.7-code",
"name": "Kimi K2.7 Code",
"release": "2026-06-12",
"context": 262144,
"output": 262144,
"cost": {
"input": 0.95,
"output": 4,
"cache_read": 0.19
},
"reasoning": true,
"efforts": [],
"tools": true,
"input": [
"text",
"image",
"video"
]
},
{
"provider": "moonshotai",
"id": "kimi-k2.7-code-highspeed",
"name": "Kimi K2.7 Code HighSpeed",
"release": "2026-06-12",
"context": 262144,
"output": 262144,
"cost": {
"input": 1.9,
"output": 8,
"cache_read": 0.38
},
"reasoning": true,
"efforts": [],
"tools": true,
"input": [
"text",
"image",
"video"
]
},
{
"provider": "moonshotai",
"id": "kimi-k2.6",
"name": "Kimi K2.6",
"release": "2026-04-20",
"context": 262144,
"output": 262144,
"cost": {
"input": 0.95,
"output": 4,
"cache_read": 0.16
},
"reasoning": true,
"efforts": [],
"tools": true,
"input": [
"text",
"image",
"video"
]
},
{
"provider": "zai",
"id": "glm-5.3-flashx",
"name": "GLM-5.3-FlashX",
"release": "2026-09-18",
"context": 1000000,
"output": 131072,
"cost": {
"input": 0.37,
"output": 1.25,
"cache_read": 0.075,
"cache_write": 0
},
"reasoning": true,
"efforts": [
"low",
"high",
"max"
],
"tools": true,
"input": [
"text",
"image",
"video",
"pdf"
]
},
{
"provider": "zai",
"id": "glm-5.3-flash",
"name": "GLM-5.3-Flash",
"release": "2026-08-26",
"context": 1000000,
"output": 131072,
"cost": {
"input": 0.15,
"output": 0.5,
"cache_read": 0.03,
"cache_write": 0
},
"reasoning": true,
"efforts": [
"low",
"high",
"max"
],
"tools": true,
"input": [
"text",
"image",
"video",
"pdf"
]
},
{
"provider": "zai",
"id": "glm-5.3",
"name": "GLM-5.3",
"release": "2026-08-14",
"context": 1000000,
"output": 131072,
"cost": {
"input": 1.4,
"output": 4.4,
"cache_read": 0.26,
"cache_write": 0
},
"reasoning": true,
"efforts": [
"low",
"high",
"max"
],
"tools": true,
"input": [
"text"
]
},
{
"provider": "zai",
"id": "glm-5.2",
"name": "GLM-5.2",
"release": "2026-06-13",
"context": 1000000,
"output": 131072,
"cost": {
"input": 1.4,
"output": 4.4,
"cache_read": 0.26,
"cache_write": 0
},
"reasoning": true,
"efforts": [
"high",
"max"
],
"tools": true,
"input": [
"text"
]
},
{
"provider": "zai",
"id": "glm-5.1",
"name": "GLM-5.1",
"release": "2026-04-07",
"context": 200000,
"output": 131072,
"cost": {
"input": 1.4,
"output": 4.4,
"cache_read": 0.26,
"cache_write": 0
},
"reasoning": true,
"efforts": [],
"tools": true,
"input": [
"text"
]
},
{
"provider": "zai",
"id": "glm-5v-turbo",
"name": "GLM-5V-Turbo",
"release": "2026-04-01",
"context": 200000,
"output": 131072,
"cost": {
"input": 1.2,
"output": 4,
"cache_read": 0.24,
"cache_write": 0
},
"reasoning": true,
"efforts": [],
"tools": true,
"input": [
"text",
"image",
"video",
"pdf"
]
},
{
"provider": "deepseek",
"id": "deepseek-flash",
"name": "DeepSeek V4.1 Flash 1017",
"release": "2026-10-17",
"context": 1048576,
"output": 393216,
"cost": {
"input": 0.15,
"output": 0.6,
"reasoning": 0.6,
"cache_read": 0.003
},
"reasoning": true,
"efforts": [
"low",
"high",
"max"
],
"tools": true,
"input": [
"text",
"image"
]
},
{
"provider": "deepseek",
"id": "deepseek-v4-flash",
"name": "DeepSeek V4 Flash",
"release": "2026-10-17",
"context": 1048576,
"output": 393216,
"cost": {
"input": 0.15,
"output": 0.6,
"reasoning": 0.6,
"cache_read": 0.003
},
"reasoning": true,
"efforts": [
"low",
"high",
"max"
],
"tools": true,
"input": [
"text",
"image"
]
},
{
"provider": "deepseek",
"id": "deepseek-v4-flash-vision-exp",
"name": "DeepSeek V4 Flash Vision Exp",
"release": "2026-10-17",
"context": 1048576,
"output": 393216,
"cost": {
"input": 0.15,
"output": 0.6,
"reasoning": 0.6,
"cache_read": 0.003
},
"reasoning": true,
"efforts": [
"low",
"high",
"max"
],
"tools": true,
"input": [
"text",
"image"
]
},
{
"provider": "deepseek",
"id": "deepseek-v4-pro",
"name": "DeepSeek V4 Pro",
"release": "2026-08-13",
"context": 1048576,
"output": 393216,
"cost": {
"input": 0.66,
"output": 1.98,
"reasoning": 1.98,
"cache_read": 0.022
},
"reasoning": true,
"efforts": [
"low",
"high",
"max"
],
"tools": true,
"input": [
"text"
]
},
{
"provider": "mistral",
"id": "deepseek-v4-1-flash-1017",
"name": "DeepSeek V4.1 Flash 1017",
"release": "2026-10-17",
"context": 1048576,
"output": 128000,
"cost": {
"input": 0.3,
"output": 1.2,
"cache_read": 0.007
},
"reasoning": true,
"efforts": [
"none",
"low",
"high",
"max"
],
"tools": true,
"input": [
"text",
"image"
]
},
{
"provider": "mistral",
"id": "mistral-large-latest",
"name": "Mistral Large (latest)",
"release": "2026-10-06",
"context": 1048576,
"output": 262144,
"cost": {
"input": 0.7,
"output": 2.1,
"cache_read": 0.07
},
"reasoning": true,
"efforts": [
"low",
"medium",
"high"
],
"tools": true,
"input": [
"text",
"image",
"pdf"
]
},
{
"provider": "mistral",
"id": "mistral-large-4",
"name": "Mistral Large 4",
"release": "2026-10-06",
"context": 1048576,
"output": 262144,
"cost": {
"input": 0.7,
"output": 2.1,
"cache_read": 0.07
},
"reasoning": true,
"efforts": [
"low",
"medium",
"high"
],
"tools": true,
"input": [
"text",
"image",
"pdf"
]
},
{
"provider": "mistral",
"id": "mistral-large-4-0-8",
"name": "Mistral Large 4.0.8",
"release": "2026-10-06",
"context": 1048576,
"output": 262144,
"cost": {
"input": 0.7,
"output": 2.1,
"cache_read": 0.07
},
"reasoning": true,
"efforts": [
"low",
"medium",
"high"
],
"tools": true,
"input": [
"text",
"image",
"pdf"
]
},
{
"provider": "mistral",
"id": "zai-glm-5-3-flash",
"name": "GLM-5.3-Flash",
"release": "2026-08-26",
"context": 1048576,
"output": 131072,
"cost": {
"input": 0.15,
"output": 0.5,
"cache_read": 0.03
},
"reasoning": true,
"efforts": [
"low",
"high",
"max"
],
"tools": true,
"input": [
"text",
"image",
"video",
"pdf"
]
},
{
"provider": "mistral",
"id": "zai-glm-5-3",
"name": "GLM-5.3",
"release": "2026-08-14",
"context": 1048576,
"output": 131072,
"cost": {
"input": 1.4,
"output": 4.4,
"cache_read": 0.14
},
"reasoning": true,
"efforts": [
"low",
"high",
"max"
],
"tools": true,
"input": [
"text"
]
}
];
