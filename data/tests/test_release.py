"""The build number in the footer (``lnldb/release.py``)."""
import os
import tempfile

from django.test import SimpleTestCase

from lnldb.release import git_sha

SHA = '0123456789abcdef0123456789abcdef01234567'
OTHER = 'fedcba9876543210fedcba9876543210fedcba98'


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as handle:
        handle.write(text)


class GitShaTests(SimpleTestCase):
    """ The build number shown in the footer is read from the ``.git`` folder without running git. """

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = folder.name

    def test_a_branch_with_its_own_ref_file(self):
        write(os.path.join(self.root, '.git', 'HEAD'), 'ref: refs/heads/dev\n')
        write(os.path.join(self.root, '.git', 'refs', 'heads', 'dev'), SHA + '\n')
        self.assertEqual(git_sha(self.root), SHA)

    def test_a_branch_whose_ref_has_been_packed(self):
        write(os.path.join(self.root, '.git', 'HEAD'), 'ref: refs/heads/dev\n')
        write(os.path.join(self.root, '.git', 'packed-refs'),
              '# pack-refs with: peeled fully-peeled sorted\n%s refs/heads/master\n%s refs/heads/dev\n' % (OTHER, SHA))
        self.assertEqual(git_sha(self.root), SHA)

    def test_a_detached_head(self):
        write(os.path.join(self.root, '.git', 'HEAD'), SHA + '\n')
        self.assertEqual(git_sha(self.root), SHA)

    def test_a_worktree_reads_the_branch_from_the_main_repository(self):
        main = os.path.join(self.root, 'main', '.git')
        write(os.path.join(main, 'refs', 'heads', 'feature'), SHA + '\n')
        write(os.path.join(main, 'worktrees', 'wt', 'HEAD'), 'ref: refs/heads/feature\n')
        write(os.path.join(main, 'worktrees', 'wt', 'commondir'), '../..\n')
        worktree = os.path.join(self.root, 'wt')
        write(os.path.join(worktree, '.git'), 'gitdir: %s\n' % os.path.join(main, 'worktrees', 'wt'))
        self.assertEqual(git_sha(worktree), SHA)

    def test_a_folder_that_is_not_a_repository(self):
        self.assertIsNone(git_sha(self.root))

    def test_a_branch_with_no_commit_yet(self):
        write(os.path.join(self.root, '.git', 'HEAD'), 'ref: refs/heads/dev\n')
        self.assertIsNone(git_sha(self.root))

    def test_a_branch_the_packed_refs_do_not_name(self):
        write(os.path.join(self.root, '.git', 'HEAD'), 'ref: refs/heads/dev\n')
        write(os.path.join(self.root, '.git', 'packed-refs'), '%s refs/heads/master\n^%s\n' % (OTHER, SHA))
        self.assertIsNone(git_sha(self.root))

    def test_a_branchs_own_file_comes_before_the_packed_refs(self):
        write(os.path.join(self.root, '.git', 'HEAD'), 'ref: refs/heads/dev\n')
        write(os.path.join(self.root, '.git', 'packed-refs'), '%s refs/heads/dev\n' % OTHER)
        write(os.path.join(self.root, '.git', 'refs', 'heads', 'dev'), SHA + '\n')
        self.assertEqual(git_sha(self.root), SHA)
        write(os.path.join(self.root, '.git', 'refs', 'heads', 'dev'), '\n')  # an empty file still answers
        self.assertIsNone(git_sha(self.root))

    def test_a_git_file_that_names_no_folder(self):
        write(os.path.join(self.root, '.git'), 'something else\n')
        self.assertIsNone(git_sha(self.root))
        write(os.path.join(self.root, '.git'), 'gitdir: %s\n' % os.path.join(self.root, 'gone'))
        self.assertIsNone(git_sha(self.root))

    def test_an_empty_or_unreadable_head(self):
        write(os.path.join(self.root, '.git', 'HEAD'), '\n')
        self.assertIsNone(git_sha(self.root))
        with open(os.path.join(self.root, '.git', 'HEAD'), 'wb') as handle:
            handle.write(b'\xff\xfe\x81')
        self.assertIsNone(git_sha(self.root))
