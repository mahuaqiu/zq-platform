import { describe, expect, it } from 'vitest';

import { buildDeployScript, resolveSelectedMachines } from './deploy-script';

const host = { id: 'T85Vqoczkf-saDyPMWT9v', ip: '192.168.0.99' };
const mac = { id: 'm-2', ip: '10.0.0.2' };
const spare = { id: 'm-3', ip: '10.0.0.3' };
const machines = [host, mac, spare];

const apiBase = 'http://192.168.0.99:9017/basic-api';
const commandTemplate = {
  id: 'Uw_ImZ8816nhcs5bmxcL3',
  type: 'command' as const,
  command: 'dir',
};

describe('resolveSelectedMachines', () => {
  it('maps selected ids to machines in selection order', () => {
    expect(
      resolveSelectedMachines(machines, ['m-3', 'T85Vqoczkf-saDyPMWT9v']),
    ).toEqual([spare, host]);
  });

  it('drops selections no longer present in the preview list', () => {
    expect(resolveSelectedMachines(machines, ['m-2', 'gone'])).toEqual([mac]);
  });
});

describe('buildDeployScript', () => {
  it('writes target machines as IPs instead of machine IDs', () => {
    const script = buildDeployScript({
      apiBase,
      template: commandTemplate,
      machines: [host, spare],
    });

    expect(script).toContain(
      'MACHINE_IPS = ["192.168.0.99","10.0.0.3"]  # 目标机器IP列表',
    );
    expect(script).toContain('"machine_ips": MACHINE_IPS');
    expect(script).not.toContain('MACHINE_IDS');
    expect(script).not.toContain('machine_ids');
    // 平台内部机器ID不应出现在对外脚本中
    expect(script).not.toContain('T85Vqoczkf-saDyPMWT9v');
  });

  it('keeps the platform address, template and command constants', () => {
    const script = buildDeployScript({
      apiBase,
      template: commandTemplate,
      machines: [host],
    });

    expect(script).toContain(
      `BASE_URL = "${apiBase}"            # 平台地址（含 /basic-api 反代前缀）`,
    );
    expect(script).toContain('TEMPLATE_ID = "Uw_ImZ8816nhcs5bmxcL3"');
    expect(script).toContain('TEMPLATE_TYPE = "command"');
    expect(script).toContain('COMMAND = "dir"');
  });

  it('outputs None as the command for non-command templates', () => {
    const script = buildDeployScript({
      apiBase,
      template: { id: 'tpl-config', type: 'config' },
      machines: [mac],
    });

    expect(script).toContain('COMMAND = None');
    expect(script).toContain('TEMPLATE_TYPE = "config"');
  });

  it('renders the command as a valid python string literal', () => {
    const script = buildDeployScript({
      apiBase,
      template: { ...commandTemplate, command: 'echo "hello 世界"' },
      machines: [host],
    });

    expect(script).toContain(String.raw`COMMAND = "echo \"hello 世界\""`);
  });
});
