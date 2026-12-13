{{- define "dynamo-model.inklingLora" -}}
# The LoRA fast path is specific to this vLLM build. Change only
# the worker's disposable copy. Never write to the model cache.
install_inkling_lora() (
  local src tmp digest
  local expected=2d58afe4991b64c8aeafcc7c9456de5c53fb6b56f591ff81786bc9f90d1f888a
  src="$(python3 -c 'import sysconfig; print(sysconfig.get_path("purelib"))')/vllm/models/inkling2/nvidia/lora.py"
  digest=$(sha256sum "$src") || return 1
  case "${digest%% *}" in
    "$expected") return 0 ;;
    bc1ac7a0415a771b5e9c76b3a26dc84799acab4e366263080c2cc129a4822954) ;;
    *) return 1 ;;
  esac
  tmp=$(mktemp "$src.XXXXXXXX") || return 1
  trap 'rm -f "$tmp"' EXIT
  patch --batch --silent --fuzz=0 --reject-file=- -o "$tmp" "$src" <<'INKLING_PATCH' || return 1
{{- required "Missing Inkling LoRA patch" (.Files.Get "files/inkling-l40s-r32.patch") | trimSuffix "\n" | nindent 0 }}
INKLING_PATCH
  echo "$expected  $tmp" | sha256sum --check --status || return 1
  chmod --reference="$src" "$tmp" && mv -f "$tmp" "$src"
)
if install_inkling_lora; then
  echo "Using Inkling BF16 LoRA accumulation"
else
  echo "Skipping Inkling LoRA profile on incompatible worker" >&2
  unset VLLM_TUNED_CONFIG_FOLDER
fi
{{- end -}}
