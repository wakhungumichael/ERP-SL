/* Copyright (c) 2026 Siakora Labs Limited. Author: Michael Wakhungu. */
export function activeNavigationPath(location: string, paths: string[]) {
  const current = location.split(/[?#]/)[0].replace(/\/$/, '') || '/';
  // Capture setup is part of Configurations, although its existing URL is kept.
  if (['/records/capture', '/records/integrations'].some(path => current === path || current.startsWith(path + '/')) && paths.includes('/records/configuration')) return '/records/configuration';
  const matches = paths.filter(path => current === path || (path !== '/' && current.startsWith(path + '/')) || (path === '/dashboard' && current === '/'));
  return matches.sort((left, right) => right.length - left.length)[0];
}

// A tab keeps its own task pages, even when their URLs belong to another menu.
// Keep the selected menu tied to the tab that owns those pages.
export function activeWorkspaceNavigationPath(location: string, root: string | undefined, paths: string[]) {
  const rootPath = root?.split(/[?#]/)[0].replace(/\/$/, '') || undefined;
  if (rootPath && paths.includes(rootPath)) return rootPath;
  return activeNavigationPath(location, paths) ?? (root ? activeNavigationPath(root, paths) : undefined);
}
