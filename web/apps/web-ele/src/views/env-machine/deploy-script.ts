import type {
  ConfigPreviewMachine,
  ConfigTemplate,
} from '#/api/core/env-machine-config';

/** 复制脚本用到的模板字段 */
export type DeployScriptTemplate = null | Pick<
  ConfigTemplate,
  'command' | 'id' | 'type'
>;

interface DeployScriptOptions {
  /** 平台 API 地址（含 /basic-api 反代前缀） */
  apiBase: string;
  template: DeployScriptTemplate;
  /** 已勾选的目标机器 */
  machines: Pick<ConfigPreviewMachine, 'id' | 'ip'>[];
}

/** 由勾选的机器 ID 反查预览列表，按勾选顺序返回对应机器 */
export function resolveSelectedMachines(
  machines: Pick<ConfigPreviewMachine, 'id' | 'ip'>[],
  selectedIds: string[],
): Pick<ConfigPreviewMachine, 'id' | 'ip'>[] {
  const byId = new Map(machines.map((m) => [m.id, m] as const));
  return selectedIds.flatMap((id) => {
    const machine = byId.get(id);
    return machine ? [machine] : [];
  });
}

/** 生成"下发命令/配置 API 调用"Python 脚本（当前确认弹窗的模板与机器选择原样落入脚本常量） */
export function buildDeployScript({
  apiBase,
  template,
  machines,
}: DeployScriptOptions): string {
  // Python 的 None 不是 JSON 的 null，空值需输出 None
  const pyLiteral = (value: unknown) =>
    value === null || value === undefined ? 'None' : JSON.stringify(value);
  const templateId = JSON.stringify(template?.id ?? '');
  const templateType = JSON.stringify(template?.type ?? 'config');
  const command =
    template?.type === 'command' ? pyLiteral(template.command) : 'None';
  // 对外脚本用 IP 指定目标机器：IP 是使用者能核对、能修改的标识，
  // 机器ID 是平台内部主键，拷出来既看不懂也改不了
  const machineIps = JSON.stringify(machines.map((m) => m.ip));
  return `# -*- coding: utf-8 -*-
"""平台下发命令/配置 API 调用脚本（由平台配置下发页面自动生成）

下发与任务进度查询接口均免鉴权，直接调用即可。

使用步骤：
1. pip install requests
2. 直接运行：python deploy_template.py
   运行命令类型为异步执行，脚本会轮询任务状态直到结束
"""
import time

import requests

BASE_URL = "${apiBase}"            # 平台地址（含 /basic-api 反代前缀）

TEMPLATE_ID = ${templateId}      # 模板ID
TEMPLATE_TYPE = ${templateType}   # config / script / command
COMMAND = ${command}  # 仅 command 类型使用；None 表示使用模板中保存的命令
MACHINE_IPS = ${machineIps}  # 目标机器IP列表

POLL_INTERVAL = 5        # 轮询间隔（秒）
MAX_POLLS = 360          # 轮询次数上限（默认 30 分钟），任务卡住时自动退出
MAX_POLL_FAILURES = 3    # 连续查询失败次数上限（网络抖动容错）


def ensure_ok(resp: requests.Response) -> None:
    """非 2xx 时先打印响应体再抛错，便于排障。"""
    if not resp.ok:
        print(f"HTTP {resp.status_code}: {resp.text[:500]}")
        resp.raise_for_status()


def deploy() -> dict:
    payload = {
        "template_id": TEMPLATE_ID,
        "machine_ips": MACHINE_IPS,
        "command": COMMAND,
    }
    resp = requests.post(
        BASE_URL + "/api/core/config-template/deploy",
        json=payload,
        timeout=10,
    )
    ensure_ok(resp)
    return resp.json()


def get_task(task_id: str) -> dict:
    resp = requests.get(
        BASE_URL + "/api/core/command-task/" + task_id + "/status",
        timeout=10,
    )
    ensure_ok(resp)
    return resp.json()


def main():
    result = deploy()
    task_id = result.get("task_id")

    if TEMPLATE_TYPE == "command" and task_id:
        print("命令已提交，任务ID:", task_id)
        poll_failures = 0
        polls = 0
        while True:
            polls += 1
            if polls > MAX_POLLS:
                print(f"已轮询 {MAX_POLLS} 次仍未结束，退出。可稍后手动查询任务 {task_id} 状态。")
                break
            try:
                detail = get_task(task_id)
                poll_failures = 0
            except requests.RequestException as exc:
                poll_failures += 1
                if poll_failures >= MAX_POLL_FAILURES:
                    print(f"连续 {MAX_POLL_FAILURES} 次查询失败，退出: {exc}")
                    raise
                print(f"查询失败({poll_failures}/{MAX_POLL_FAILURES})，重试中: {exc}")
                time.sleep(POLL_INTERVAL)
                continue
            print(
                "状态:",
                detail.get("status"),
                "成功:",
                detail.get("success_count"),
                "失败:",
                detail.get("failed_count"),
            )
            if detail.get("status") in ("success", "failed", "partial"):
                print("执行结果详情:", detail.get("result_detail"))
                break
            time.sleep(POLL_INTERVAL)
    else:
        print("下发结果:", result)


if __name__ == "__main__":
    main()
`;
}
