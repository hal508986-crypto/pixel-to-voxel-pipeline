import { posix, win32 } from 'node:path';

export function reportPath(repositoryRoot, filePath) {
  const windowsPath = /^[A-Za-z]:[\\/]/.test(repositoryRoot);
  const pathApi = windowsPath ? win32 : posix;
  if (!pathApi.isAbsolute(repositoryRoot) || !pathApi.isAbsolute(filePath)) {
    throw new Error('Repository root and report file must both be absolute paths.');
  }

  const relativePath = pathApi.relative(repositoryRoot, filePath);
  if (relativePath === '..' || relativePath.startsWith(`..${pathApi.sep}`) || pathApi.isAbsolute(relativePath)) {
    throw new Error('Report file must remain inside the repository root.');
  }
  return relativePath.split(pathApi.sep).join('/');
}
