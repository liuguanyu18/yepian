# THNL 知识库服务契约

默认使用 `THNL_KNOWLEDGE_DATA_ROOT` 下的本地知识服务。设置 `THNL_KNOWLEDGE_API_URL` 后，检索和文档读取可切换为独立 HTTP 服务，聊天和 Skill 契约无需变化。

## 本地管理接口

- `GET /api/v1/knowledge/status`：统计文档与索引状态。
- `GET /api/v1/knowledge/documents`：文档列表。
- `POST /api/v1/knowledge/documents`：上传 Base64 编码的 PDF、DOCX、Markdown、TXT、JSON 或 CSV。
- `GET /api/v1/knowledge/documents/{document_id}/preview`：查看解析预览。
- `POST /api/v1/knowledge/documents/{document_id}/reindex`：重新解析和索引。
- `DELETE /api/v1/knowledge/documents/{document_id}`：删除文档及其索引。
- `GET /api/v1/knowledge/documents/{document_id}/content`：按文档 ID 和可选 chunk ID 受限读取。
- `POST /api/v1/knowledge/search`：检索测试及 Skill 检索。

生产环境建议设置 `THNL_KNOWLEDGE_ADMIN_TOKEN`。设置后，文档列表、上传、预览、重建索引和删除接口必须携带 `X-Knowledge-Admin-Token`；聊天检索接口不接收该管理密钥。

## 外部服务契约 v1

任务 API 会调用：

`POST {THNL_KNOWLEDGE_API_URL}/search`

请求：

```json
{
  "query": "高压涡轮一级方案设计与参数优化",
  "source_id": "turbine-design",
  "top_k": 5,
  "filters": {}
}
```

响应可使用 `items`、`results` 或 `documents` 字段：

```json
{
  "items": [
    {
      "id": "doc-1",
      "title": "一维设计规范",
      "content": "知识正文",
      "source": "internal://doc-1",
      "score": 0.92,
      "metadata": {}
    }
  ]
}
```

每次任务检索到的片段会固化为该任务的 `input/knowledge.md`，以只读方式挂载到 THNL 容器，并通过 `--knowledge /input/knowledge.md` 传入任务解析器，保证结果可追溯。

平台接口：

- `GET /api/v1/knowledge/status`：读取接入状态。
- `POST /api/v1/knowledge/search`：单独测试知识检索。
- `POST /api/v1/tasks` 的可选 `knowledge` 字段：创建任务时启用知识检索。
