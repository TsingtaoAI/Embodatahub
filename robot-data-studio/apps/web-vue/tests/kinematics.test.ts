import { createApp, nextTick } from 'vue'
import KinematicsConfig from '../src/components/quality/KinematicsConfig.vue'
import { translations } from '../src/i18n'

test('loads and saves kinematics configuration', async () => {
  const host = document.createElement('div')
  document.body.append(host)
  const onSave = vi.fn()
  const detail = {
    parameters: {
      urdf_path: '/robot.urdf', end_effector_link: 'tool', joint_names: ['joint1', 'joint2'],
      joint_state_indices: [0, 1], eef_position_indices: [2, 3, 4],
      position_tolerance: 0.05, resolve_tcp_offset: true,
    },
  }
  const app = createApp(KinematicsConfig, { copy: translations.en, detail, saving: false, onSave })
  app.mount(host)
  await nextTick()
  const button = [...host.querySelectorAll('button')].find((item) => item.textContent?.trim() === translations.en.kinematics.saveConfig)!
  button.click()
  expect(onSave).toHaveBeenCalledWith({ kinematics: detail.parameters })
  app.unmount()
  host.remove()
})
