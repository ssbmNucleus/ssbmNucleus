const modeSections = { nucleus: 'nucleus', nucleome: 'replays', play: 'unlocked' }

export function settingsTabs({ assistant, tracker, unlocked, record }) {
  return [
    { id: 'general', label: 'General' },
    { id: 'setup', label: 'Files & setup' },
    ...(!record ? [{ id: 'account', label: 'Account' }] : []),
    { id: 'storage', label: 'Storage & backups' },
    { id: 'nucleus', label: 'Nucleus', sections: [
      { id: 'nucleus', label: 'Tools & Vault' },
      ...(assistant && !record ? [{ id: 'ai', label: 'AI' }] : []),
    ] },
    ...(tracker ? [{ id: 'tracker', label: 'Tracker', sections: [
      { id: 'replays', label: 'Replays' },
      { id: 'cloud', label: 'Cloud' },
    ] }] : []),
    ...(unlocked ? [{ id: 'unlocked', label: 'Unlocked' }] : []),
  ]
}

export function resolveSettingsSection(mode, section, tabs) {
  const find = id => {
    const tab = tabs.find(tab => tab.id === id || tab.sections?.some(section => section.id === id))
    if (!tab) return null
    const selected = tab.sections?.find(section => section.id === id) ?? tab.sections?.[0] ?? tab
    return { tab: tab.id, section: selected.id }
  }
  // Old links: Patreon and Tournaments (start.gg) both live in Account now.
  return find(section === 'patreon' || section === 'tournaments' ? 'account' : section) ?? find(modeSections[mode]) ?? find('general')
}
