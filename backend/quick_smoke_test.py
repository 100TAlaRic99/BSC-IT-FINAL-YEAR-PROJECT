from sentimentAnalysisService import sentiment_service

samples = [
    "I love this movie! It's absolutely amazing!",
    "The app looks beautiful and runs smoothly most of the time, but the frequent crashes during important tasks make it hard to trust.",
    "Great job breaking it, devs. 🙃",
    "It works as expected. No major issues, nothing remarkable."
]

for s in samples:
    r = sentiment_service.analyze_sentiment(s, show_details=True)
    print('\nTEXT:', s)
    for k,v in r.items():
        if k == 'details':
            print('  details:')
            for dk,dv in v.items():
                print(f'    {dk}: {dv}')
        else:
            print(f'  {k}: {v}')
