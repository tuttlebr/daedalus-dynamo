{{- define "dynamo-model.inklingKernels" -}}
# Stage the complete change before installing anything. Only the worker's
# disposable vLLM package is writable here. Keep the dispatcher last.
install_inkling_kernels() (
  local src tmp file prior
  local -a files=(moe_sm90.py attention_l40s.py attention.py attention_sm90.py)
  local -a installed=()
  src="$(python3 -c 'import sysconfig; print(sysconfig.get_path("purelib"))')/vllm/models/inkling2/nvidia/ops"
  cd "$src" || return 1
  check_inkling_kernels() {
    sha256sum --check --status <<'INKLING_TUNED'
584a43fd5409c5ef509a6435ecf3e4c0033a5f846150c6d92d45bf10b17bf832  moe_sm90.py
8fa2a118d3ed4516b121a6623c66086717e1cbdffbe52a2e5a4df15c04832e75  attention_l40s.py
47b5a8b4fa3197f5c6463296ec22a3df939aa8eac68cd3fc54e5409c0ba849bc  attention.py
de388482c09932b412796970e757c4a2d992160b68ccf43df1c9714358cc09e8  attention_sm90.py
INKLING_TUNED
  }
  if check_inkling_kernels; then return 0; fi
  sha256sum --check --status <<'INKLING_ORIGINAL' || return 1
09c338cfd5970fb92b0d47af6cb42fec4250f9faa61f77ff632a794e82e75108  moe_sm90.py
1218e74760ab109ca42c79d4926db240d2a3b7b9cc3f83da717d65518e657d50  attention_l40s.py
e33021fc1e295fd2a7a789a488eb443ad38f3921e777ac3bdfb9a30e25d5cde4  attention.py
4829372afe14853e24a6fbf1ae3796c1060f9114c233a55d14b9d5f4cf5f37d3  attention_sm90.py
INKLING_ORIGINAL
  tmp=$(mktemp -d .inkling.XXXXXXXX) || return 1
  trap 'rm -rf -- "$tmp"' EXIT
  cp -p "${files[@]}" "$tmp/" || return 1
  patch -d "$tmp" -p1 --batch --silent --fuzz=0 --reject-file=- <<'INKLING_KERNELS' || return 1
{{- required "Missing Inkling TP2 kernel patch" (.Files.Get "files/inkling-l40s-tp2.patch") | trimSuffix "\n" | nindent 0 }}
INKLING_KERNELS
  (cd "$tmp" && check_inkling_kernels) || return 1
  mkdir "$tmp/original" || return 1
  cp -p "${files[@]}" "$tmp/original/" || return 1
  for file in "${files[@]}"; do
    if ! mv -f "$tmp/$file" "$file"; then
      for prior in "${installed[@]}"; do
        mv -f "$tmp/original/$prior" "$prior" || return 2
      done
      return 1
    fi
    installed+=("$file")
  done
)
if install_inkling_kernels; then
  echo "Using Inkling L40S TP2 kernels"
elif [[ $? == 2 ]]; then
  echo "Could not restore the original Inkling worker files" >&2
  exit 1
else
  echo "Skipping Inkling L40S TP2 kernels on incompatible worker" >&2
fi
{{- end -}}
