import { cn } from "./cn.js";

/** An icon of the shared Tabler sprite. */
export const Icon = ({ name, className }) => (
  <svg data-slot="icon" className={cn("tw:size-4 tw:shrink-0", className)} aria-hidden="true"><use href={`${import.meta.env.BASE_URL}vendor/icons.svg#i-${name}`} /></svg>
);

// Marks of vendor/providers.svg (LobeHub, MIT); the server's ids that differ from the mark's name.
const MARKS = new Set(("ai21 amazon_bedrock anthropic anthropic_api assemblyai azure azure_ai_foundry baseten bigmodel_zhipu_ai cerebras chatgpt chutes cloudflare codestral cognition cohere cometapi copilot dashscope deepinfra deepseek fal_ai "
  + "featherless featherless_ai fireworks_ai friendli friendliai gemini github_models glm google_ai_studio groq hugging_face huggingface hyperbolic inception kimi lambda_ai lm_studio meta_llama minimax mistral modelscope moonshot morph nebius "
  + "nlp_cloud novita nvidia nvidia_nim ollama openai openai_api openrouter parasail perplexity poe qwen qwencloud reka replicate sagemaker sambanova snowflake stepfun streamlake tencent together together_ai v0 vercel vercel_ai_gateway "
  + "vertex_ai vertexai vllm volcengine wandb watsonx weights_biases xai zai").split(" "));
const ALIAS = { claude: "anthropic", zai_glm: "zai", ai21_chat: "ai21", azure_ai: "azure_ai_foundry", bedrock: "amazon_bedrock", bedrock_mantle: "amazon_bedrock", amazon_nova: "amazon_bedrock", cohere_chat: "cohere", gemini_api: "google_ai_studio",
  github: "github_models", hosted_vllm: "vllm", llamafile: "lm_studio", meta: "meta_llama", microsoft_365_copilot: "copilot", ollama_chat: "ollama", qwen_ai_platform: "qwen", sagemaker_chat: "sagemaker", sagemaker_nova: "sagemaker", vertex_ai_beta: "vertex_ai" };
const slug = (name) => name.toLowerCase().replace(/[^a-z0-9]+/g, "_");

/** A provider's one-colour logo, or its first two letters. */
export function ProviderMark({ id, name = id, icon }) {
  const mark = [ALIAS[id], id, slug(name)].find((m) => MARKS.has(m));
  return (
    <span data-slot="provider-mark" aria-hidden="true" className="tw:grid tw:size-7 tw:shrink-0 tw:place-items-center tw:rounded-md tw:bg-raised tw:text-xs tw:font-semibold tw:text-foreground">
      {icon ? <Icon name={icon} /> : mark ? <svg className="tw:size-4.5 tw:fill-current"><use href={`/kc-plugin/vendor/providers.svg#p-${mark}`} /></svg> : name.replace(/[^A-Za-z0-9]/g, "").slice(0, 2)}
    </span>
  );
}
