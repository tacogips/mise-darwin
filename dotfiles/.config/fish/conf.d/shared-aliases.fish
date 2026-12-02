alias fa='fd -H'
alias gac='git add .; git commit -am'
alias dc='docker compose'
alias lg='lazygit'
alias ldc='lazydocker'

alias gch='git checkout'
alias htop='btm'
alias cc='cargo check'
alias cb='cargo check'
alias kin='kinko unlock'
alias kiro='kiro-cli'
alias pyac='source ./venv/bin/activate.fish'
alias tm='herdr'
alias vim='nvim'
alias n='nvim'
alias cleanup="find . -type f -name '*.DS_Store' -ls -delete"

# Codex 0.147.0 distinguishes Ctrl-I from Tab with keyboard enhancement enabled,
# but completion handles only Tab. Re-test Ctrl-I after future Codex updates.
function co --description 'Codex GPT-6.2 Sol with medium reasoning'
    command codex --dangerously-bypass-approvals-and-sandbox --model gpt-6.2-sol -c 'model_reasoning_effort="medium"' $argv
end

function pic --description 'Pi with OpenAI GPT-6.2 Sol'
    command pi --provider openai --model gpt-6.2-sol $argv
end

function ag --description 'Antigravity CLI with Gemini 4 Neon'
    command agy --dangerously-skip-permissions --model gemini-4-neon-medium $argv
end

function kr --description 'Kiro CLI with Amazon Ergo 1.0 (yolo mode)'
    set -l catalog "$(command kiro-cli chat --list-models --format json)"
    or return 1

    set -l models (printf '%s\n' "$catalog" | command jq -r '
        [.models[]
         | select([.model_name, .display_name, .model_id]
                  | map(strings | ascii_downcase)
                  | any(test("^(amazon[ .-])?ergo([ -]1[.-]0)?$")))
         | .model_id | strings]
        | unique[]
    ')
    or return 1

    switch (count $models)
        case 0
            echo 'kr: Your signed-in Kiro account does not list Amazon Ergo 1.0. Run kiro-cli chat --list-models to see available models.' >&2
            return 1
        case 1
            command kiro-cli chat --trust-all-tools --model "$models[1]" $argv
        case '*'
            printf 'kr: Multiple Amazon Ergo 1.0 model IDs match: %s\n' (string join ', ' $models) >&2
            return 1
    end
end

function cot --description 'Codex Sol with medium reasoning'
    command codex --dangerously-bypass-approvals-and-sandbox --model gpt-6-sol -c 'model_reasoning_effort="medium"' $argv
end

function col --description 'Codex Luna with medium reasoning'
    command codex --dangerously-bypass-approvals-and-sandbox --model gpt-6-luna -c 'model_reasoning_effort="medium"' $argv
end

function cor --description 'Resume a Codex session'
    command codex --dangerously-bypass-approvals-and-sandbox --model gpt-6-astra resume $argv
end

function corl --description 'Resume the last Codex session'
    command codex --dangerously-bypass-approvals-and-sandbox --model gpt-6-astra resume --last $argv
end

function cr --description 'Cursor Agent with Composer'
    command cursor-agent --yolo --approve-mcps --model composer-2.5 $argv
end

function cro --description 'Cursor Agent with GPT-6 Astra'
    command cursor-agent --yolo --approve-mcps --model gpt-6-astra $argv
end

function crc --description 'Cursor Agent with Claude Opus'
    command cursor-agent --yolo --approve-mcps --model claude-opus-5-5-high $argv
end

function crr --description 'List Cursor Agent sessions'
    command cursor-agent --yolo --approve-mcps ls $argv
end

function crrl --description 'Resume the latest Cursor Agent session'
    command cursor-agent --yolo --approve-mcps resume $argv
end

function __codex_sakana_run
    set -l model $argv[1]
    set -e argv[1]
    set -q SAKANA_API_KEY; or set -lx SAKANA_API_KEY "$SAKANA_AI_API_KEY"
    command codex --dangerously-bypass-approvals-and-sandbox --model $model \
        -c 'model_provider="sakana"' \
        -c 'model_providers.sakana.name="Sakana API"' \
        -c 'model_providers.sakana.base_url="https://api.sakana.ai/v1"' \
        -c 'model_providers.sakana.env_key="SAKANA_API_KEY"' \
        -c 'model_providers.sakana.wire_api="responses"' \
        -c model_providers.sakana.stream_idle_timeout_ms=7200000 \
        -c model_providers.sakana.stream_max_retries=5 \
        -c model_providers.sakana.request_max_retries=4 \
        -c 'model_reasoning_effort="high"' \
        -c features.image_generation=false \
        -c features.apps=false \
        $argv
end

function cof --description 'Codex with Sakana Fugu'
    __codex_sakana_run fugu $argv
end

function cofu --description 'Codex with Sakana Fugu Ultra'
    __codex_sakana_run fugu-ultra $argv
end

function codex-fugu --description 'Codex with Sakana Fugu'
    __codex_sakana_run fugu $argv
end
