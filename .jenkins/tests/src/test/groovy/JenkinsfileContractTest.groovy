import com.lesfurets.jenkins.unit.declarative.DeclarativePipelineTest
import org.junit.Before
import org.junit.Test

import static org.junit.Assert.assertEquals
import static org.junit.Assert.assertTrue
import static org.junit.Assert.fail

class JenkinsfileContractTest extends DeclarativePipelineTest {
    private final List<String> commands = []
    private final List<Map> archivedArtifacts = []
    private String failingCommand

    JenkinsfileContractTest() {
        scriptRoots = ['..'] as String[]
    }

    @Before
    @Override
    void setUp() throws Exception {
        super.setUp()
        helper.registerAllowedMethod('sh', [String], { String command ->
            this.commands.add(command)
            if (command == this.failingCommand) {
                throw new RuntimeException("mocked Pipeline command failure: ${command}")
            }
        })
        helper.registerAllowedMethod('archiveArtifacts', [Map], { Map options ->
            this.archivedArtifacts.add(options)
        })
    }

    @Test
    void buildPipelineRunsGatesBeforeArchiving() {
        runScript('build/Jenkinsfile')

        assertEquals(
            [
                'make setup',
                'make check',
                'make build',
                'make docker-build',
                'make docker-test IMAGE=flex-cli:local',
            ],
            commands
        )
        assertSuccessfulArchive()
        assertNoPublishingOrPushing()
    }

    @Test
    void failedBuildCheckStopsBuildAndArchiving() {
        failingCommand = 'make check'

        runExpectingFailure('build/Jenkinsfile')

        assertEquals(['make setup', 'make check'], commands)
        assertTrue(archivedArtifacts.isEmpty())
    }

    @Test
    void releasePipelineValidatesBeforePreparingArtifacts() {
        runScript('release/Jenkinsfile')

        assertEquals(
            [
                'make release-check TAG="$TAG_NAME"',
                'make setup',
                'make check',
                'make build',
                'make docker-build',
                'make docker-test IMAGE=flex-cli:local',
                'make docker-package',
            ],
            commands
        )
        assertSuccessfulArchive()
        assertNoPublishingOrPushing()
    }

    @Test
    void mismatchedReleaseTagStopsPreparationAndArchiving() {
        failingCommand = 'make release-check TAG="$TAG_NAME"'

        runExpectingFailure('release/Jenkinsfile')

        assertEquals(['make release-check TAG="$TAG_NAME"'], commands)
        assertTrue(archivedArtifacts.isEmpty())
    }

    private void runExpectingFailure(String scriptName) {
        try {
            runScript(scriptName)
            fail('Expected the mocked Pipeline command to fail')
        } catch (RuntimeException error) {
            assertTrue(error.toString().contains('mocked Pipeline command failure'))
        }
    }

    private void assertSuccessfulArchive() {
        assertEquals(1, archivedArtifacts.size())
        assertEquals('dist/**', archivedArtifacts[0].artifacts)
        assertEquals(true, archivedArtifacts[0].fingerprint)
    }

    private void assertNoPublishingOrPushing() {
        assertTrue(
            commands.every { command ->
                !(command =~ /(?i)\b(git\s+push|publish|gh\s+release)\b/)
            }
        )
    }
}
