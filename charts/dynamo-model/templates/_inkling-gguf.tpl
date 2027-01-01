{{- define "dynamo-model.inklingGguf" -}}
{{- $gguf := .Values.worker.inklingGguf -}}
# Separate the public model name and processor snapshot from the text weights.
export INKLING_SUPPORT_SNAPSHOT="$model_path"
gguf_dir="{{ .Values.modelCache.mountPath }}/gguf/{{ $gguf.repository }}/{{ $gguf.revision }}"
export INKLING_GGUF_FILE="$gguf_dir/{{ $gguf.file }}"
verify_gguf() {
  printf '%s  %s\n' {{ $gguf.sha256 | squote }} "$INKLING_GGUF_FILE" | sha256sum --check --status
}
if ! verify_gguf 2>/dev/null; then
  hf download {{ $gguf.repository | squote }} {{ $gguf.file | squote }} \
    --revision {{ $gguf.revision | squote }} --local-dir "$gguf_dir" --force-download
  verify_gguf || { echo "Inkling GGUF digest mismatch" >&2; exit 1; }
fi
echo "Verified {{ $gguf.repository }} at {{ $gguf.revision }} ({{ $gguf.sha256 }})"
for file in config.json generation_config.json hf_quant_config.json processor_config.json \
            special_tokens_map.json tokenizer.json tokenizer_config.json chat_template.jinja mtp.safetensors; do
  test -s "$INKLING_SUPPORT_SNAPSHOT/$file"
  ln -sfn "$INKLING_SUPPORT_SNAPSHOT/$file" "$gguf_dir/$file"
done
model_path="$gguf_dir"

# Install only in this worker's writable layer. An unrecognized image must
# stop here, before registering the public ID with the wrong checkpoint.
install_inkling_gguf() (
  set -e
  cd "$(python3 -c 'import sysconfig; print(sysconfig.get_path("purelib"))')/vllm/models/inkling2/nvidia"
  check_gguf_loader() {
    sha256sum --check --status <<'PATCHED'
398f4ed1b34fc1aa0419e5e6e665f500e83a0bb0fc2d8c5fb596173cd964543d  model.py
1c2582d8042f137bccd598d6b33e44f17912fde42ac1a88398f04a728365efa2  moe.py
PATCHED
  }
  if ! check_gguf_loader; then
    sha256sum --check <<'ORIGINAL'
7665dddf51148cfd11910669d5ffd7a4879145ffaaa7325320eb83c79f6cf5b7  model.py
d9cd5aafd3608837604e779e82fb3104ce2561efa7522da4bd5dfbc8dd384835  moe.py
ORIGINAL
    patch -p1 --batch --silent --fuzz=0 <<'PATCH'
{{- required "Missing Inkling GGUF patch" (.Files.Get "files/inkling-gguf.patch") | trimSuffix "\n" | nindent 0 }}
PATCH
    check_gguf_loader
  fi
  {{- range $file := list "inkling_gguf.py" "inkling_gguf_moe.py" }}
  cat > {{ $file }} <<'MODULE'
{{- required "Missing Inkling GGUF module" ($.Files.Get (printf "files/%s" $file)) | trimSuffix "\n" | nindent 0 }}
MODULE
  {{- end }}
  python3 -m py_compile model.py moe.py inkling_gguf.py inkling_gguf_moe.py
)
install_inkling_gguf
{{- end -}}
