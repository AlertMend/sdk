console.log('about to crash');
setTimeout(() => {
  if (process.argv[2] === 'reject') Promise.reject(new RangeError('bad stock'));
  else throw new RangeError('bad stock');
}, 50);
