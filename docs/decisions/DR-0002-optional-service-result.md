# DR-0002：ServiceResult 支持成功空值

- 状态：已接受
- 日期：2026-07-20

## 原因

`ModelProfileService.get_active_profile()` 的合法初始状态是“调用成功且当前没有活动配置”，返回类型为 `ServiceResult[ModelProfileDTO | None]`。原结果校验器无法表达该状态，会把它映射成内部错误并导致首次启动失败。

## 契约变化

`ServiceResult` 增加不参与序列化的 `outcome` 构造标记。`ServiceResult.success(None)` 合法；直接调用 `ServiceResult()` 仍然非法；成功结果不得包含错误，失败结果必须只包含错误。

## 兼容性与影响

已有 `value`、`error`、`is_success` 和服务层 `ok` 语义保持不变，序列化输出不增加字段。服务层统一通过 `success`/`failure` 工厂构造结果。受影响模块：模型配置、所有可能返回可选值的服务方法、UI 首次启动。

