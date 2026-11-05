export default function access(initialState: { capabilities?: { read?: boolean; write?: boolean } }) {
  return {
    canReadAdministration: !!initialState?.capabilities?.read,
    canManageAdministration: !!initialState?.capabilities?.write,
  };
}
