# Offline testimony embeddings

Testimony vectors are generated locally with the same pinned full-precision BGE ONNX model, tokenizer, and normalization as the online embedding service. Each passage combines the approved title and the selected text. The tokenizer keeps the opening within the 512-token limit, including special tokens. Testimony passages use no query instruction.

## Verify the model with fictional stories

From the repository root, use Python 3.12 and the embedding service dependencies:

```sh
python -m pip install -r ml-service/requirements.txt
python ml-service/prepare_model.py
python ml-service/embed_testimonies.py --fixtures
```

The fixture run generates 30 fictional vectors and checks that each has 512 finite values and unit length. It uses the local model files and needs no database credentials. Pass `--model-assets PATH` to reuse an existing model cache. The batch checks both asset hashes before inference.

## Run a reviewed batch against staging

Apply the versioned embeddings migration to staging first. Set `SUPABASE_URL` to the staging API URL and load `SUPABASE_SECRET_KEY` from your secret store. A legacy `SUPABASE_SERVICE_ROLE_KEY` also works. Use a private environment and keep the credentials out of notebook cells, output, and Git. In Colab, use a Python 3.12 runtime or environment and supply the staging key through its secret store.

1. Save an input selection under the ignored `pipeline/work/` directory. List each testimony UUID and exactly one allowed field. Choose `body` for the original opening, `processed_body` for the formatted opening, or `excerpt` when only the editorial summary is approved for embeddings.

   ```json
   [{"id":"00000000-0000-4000-8000-0000000000f1","field":"excerpt"}]
   ```

2. Run the default dry run. It reports the passage SHA-256 and whether the vector is current. It receives no article text, runs no model, and writes no rows.

   ```sh
   python ml-service/embed_testimonies.py --manifest pipeline/work/embedding-inputs.json
   ```

3. Review the title and chosen text and confirm permission to use that version specifically for embeddings. Add the corresponding `input_sha256` from the dry-run report to the manifest as `approved_sha256`. Exclude any entries without permission. The apply command requires an approved hash for every selected row.

   ```sh
   python ml-service/embed_testimonies.py --manifest pipeline/work/embedding-inputs.json --apply --confirm-host ejvymlkjxcupnkxtzdtv.supabase.co
   ```

Apply rechecks source and testimony approval and the exact passage hash before saving a vector. If the text changes during a run, review and approve the new hash before retrying. The hash covers the title and entire selected field so a text revision requires a new approval, even when the edit falls beyond the token limit. The output reports status, IDs, and hashes without article text or vector values.

## Read vectors for ranking

Use `current_testimony_embeddings` with the exact `model_name`, `model_version`, and `embedding_dim`. The view serves only approved published stories with vectors matching the current text. The database keeps one vector per testimony and model/export pair. A repeat with the same input leaves it intact. A new export gets a separate version so ranking can switch after the new catalog has been generated.

`model_version` combines the pinned model revision and the ONNX export revision. Each row also records both revisions separately, its input field and SHA-256, and generation time.
