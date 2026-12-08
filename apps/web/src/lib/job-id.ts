const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** Job ids are UUIDs. Checked before an id from the URL goes into an API path,
 * so "../" or other path tricks never reach the API. */
export function isJobId(value: string): boolean {
  return UUID.test(value);
}
