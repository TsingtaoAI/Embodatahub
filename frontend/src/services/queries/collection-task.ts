import { filteredProjects } from 'src/services/queries/project';
import {
    getCollectionTasksByProject,
    type CollectionTaskSummary,
} from 'src/services/queries/rds';

export interface CollectionTaskRow extends CollectionTaskSummary {
    projectName: string;
}

export async function getAllCollectionTasks(): Promise<CollectionTaskRow[]> {
    const pageSize = 100;
    const firstPage = await filteredProjects(pageSize, 0, 'name');
    const projects = [...firstPage.data];
    for (let skip = pageSize; skip < firstPage.count; skip += pageSize) {
        const page = await filteredProjects(pageSize, skip, 'name');
        projects.push(...page.data);
    }

    const rows: CollectionTaskRow[] = [];
    for (let index = 0; index < projects.length; index += 10) {
        const batch = projects.slice(index, index + 10);
        const results = await Promise.all(
            batch.map(async (project) => ({
                projectName: project.name,
                tasks: await getCollectionTasksByProject(project.uuid),
            })),
        );
        for (const result of results) {
            rows.push(
                ...result.tasks.map((task) => ({
                    ...task,
                    projectName: result.projectName,
                })),
            );
        }
    }
    return rows.sort((left, right) =>
        left.projectName.localeCompare(right.projectName),
    );
}
