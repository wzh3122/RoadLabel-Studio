# DR-0001：初始共享契约

- 状态：已接受
- 范围：空仓库首次集成

## 决策

共享 DTO 位于 `roadlabel.domain.dto`，统一错误位于 `roadlabel.errors`。DTO 不包含 `api_key`；运行时模型配置使用 `SecretStr`，持久化配置只保存凭据引用。服务层通过 Protocol 依赖仓储和密钥存储。导出器仅接收冻结 `ExportSnapshot`。

## 兼容性

这是仓库首个契约版本，无既有调用方。后续字段增加应提供默认值；字段删除、重命名或语义变化需新增决策记录。

