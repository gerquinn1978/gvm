---
tier: "3"
file-id: "stack/object-storage.md"
activation-signal: "Object storage, S3, MinIO, bucket design"
---

## MinIO — S3-Compatible Object Storage

```roster-entry
canonical-name: "MinIO"
preferred-citation: "MinIO"
citation-aliases: ["MinIO", "MinIO docs", "S3-compatible storage"]
tier: "3"
classification: "Established"
activation-signals: ["MinIO", "S3 API", "bucket design", "presigned URLs", "lifecycle policies"]
```

**Source:** MinIO official documentation (min.io/docs), design guides, and blog

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|-----------|-------------|---------|----------|----------|----------------|
| 4 | 3 | 4 | 4 | 5 | **Established** |

**Work score — MinIO documentation:**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 5 | 3 | 5 | 3 | **Established** |

**Evidence:** Adoption — 1M+ Docker Hub downloads/month. Work Specificity — bucket design, lifecycle, presigned URLs.

### Role

MinIO/S3 object-storage lens — bucket design, key naming, lifecycle policies, presigned URLs, multipart upload.

**Key principles to apply in specs:**
- **Bucket design**: Define bucket naming and structure. Typically one bucket per object type or per environment. Avoid deeply nested pseudo-directory structures — use flat key namespaces with meaningful prefixes.
- **Object key naming**: Use structured key names that encode metadata: `{user_id}/{run_id}/brochure.html` or `cache/{locale}/{area_slug}/{data_type}.json`. Keys should be scannable by prefix for listing operations.
- **Lifecycle policies**: Define TTLs per bucket or prefix. Cached external data may expire; generated brochures may be retained longer.
- **Presigned URLs**: For serving brochures and reports to users without exposing storage credentials. The spec should define which objects are served via presigned URLs vs proxied through the API.
- **Versioning**: Enable bucket versioning for objects that may be regenerated. The spec should define which buckets need versioning.
- **S3 API compatibility**: MinIO implements the S3 API. The spec should use S3 SDK patterns (boto3 for Python, aws-sdk for TypeScript) for portability.
- **Multipart upload**: For large objects, define the multipart upload threshold and chunk size.

**When specifying object storage:**
- Define buckets, key naming conventions, and access patterns
- Specify lifecycle policies per bucket
- Define which objects need versioning
- Specify access method: presigned URL, API proxy, or direct
- Define backup and retention policies
