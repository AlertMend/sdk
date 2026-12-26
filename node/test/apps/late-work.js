console.log('main done');
if (process.argv[2] === 'code') process.exitCode = 3;
else process.once('beforeExit', () => setTimeout(() => console.log('late work done'), 2500));
