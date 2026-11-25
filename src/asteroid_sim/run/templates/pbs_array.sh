#!/bin/bash -l
#PBS -N {job_name}
#PBS -q {queue}
#PBS -l select=1:ncpus={ncpus}:mem={mem}
#PBS -l walltime={walltime}
{project_line}{array_line}{email_lines}#PBS -o {console_dir}/
#PBS -j oe

{setup_lines}
{python} -m asteroid_sim run-one {project_dir} --task-file {task_file} --task-index {task_index}
